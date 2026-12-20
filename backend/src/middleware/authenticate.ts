import { timingSafeEqual } from "node:crypto";
import type { NextFunction, Request, Response } from "express";
import jwt, { type JwtHeader, type SigningKeyCallback } from "jsonwebtoken";
import jwksRsa from "jwks-rsa";
import { getConfig } from "../config/env";
import type { AuthenticatedUser } from "../types/domain";
import { UnauthorizedError } from "../utils/errors";
import { logger } from "../utils/logger";

let jwksClient: jwksRsa.JwksClient | null = null;
let cachedIssuer = "";

function getJwksClient(issuer: string): jwksRsa.JwksClient {
  if (!jwksClient || cachedIssuer !== issuer) {
    cachedIssuer = issuer;
    jwksClient = jwksRsa({
      jwksUri: `${issuer}/.well-known/jwks.json`,
      cache: true,
      cacheMaxEntries: 10,
      cacheMaxAge: 10 * 60 * 1000,
      rateLimit: true,
      jwksRequestsPerMinute: 10,
    });
  }
  return jwksClient;
}

function getSigningKey(issuer: string) {
  const client = getJwksClient(issuer);
  return (header: JwtHeader, callback: SigningKeyCallback) => {
    if (!header.kid) {
      callback(new Error("Missing kid in token header"));
      return;
    }
    client.getSigningKey(header.kid, (err, key) => {
      if (err) {
        callback(err);
        return;
      }
      const signingKey = key?.getPublicKey();
      callback(null, signingKey);
    });
  };
}

function resolveRole(groups: string[]): AuthenticatedUser["role"] {
  if (groups.includes("admin")) return "admin";
  if (groups.includes("educator")) return "educator";
  return "learner";
}

function verifyCognitoToken(token: string): Promise<AuthenticatedUser> {
  const config = getConfig();
  const issuer = `https://cognito-idp.${config.awsRegion}.amazonaws.com/${config.cognitoUserPoolId}`;

  return new Promise((resolve, reject) => {
    jwt.verify(
      token,
      getSigningKey(issuer),
      {
        issuer,
        algorithms: ["RS256"],
      },
      (err, decoded) => {
        if (err || !decoded || typeof decoded === "string") {
          reject(new UnauthorizedError("Invalid or expired authentication token"));
          return;
        }
        const payload = decoded as Record<string, unknown>;
        const tokenUse = payload.token_use;
        if (tokenUse !== "id" && tokenUse !== "access") {
          reject(new UnauthorizedError("Unsupported token use"));
          return;
        }
        if (config.cognitoClientId) {
          const aud = tokenUse === "id" ? payload.aud : payload.client_id;
          if (aud !== config.cognitoClientId) {
            reject(new UnauthorizedError("Token audience mismatch"));
            return;
          }
        }
        const sub = typeof payload.sub === "string" ? payload.sub : "";
        if (!sub) {
          reject(new UnauthorizedError("Token missing subject claim"));
          return;
        }
        const groups = Array.isArray(payload["cognito:groups"])
          ? payload["cognito:groups"].filter((g): g is string => typeof g === "string")
          : [];
        resolve({
          userId: sub,
          email: typeof payload.email === "string" ? payload.email : "",
          name:
            typeof payload.name === "string"
              ? payload.name
              : typeof payload["cognito:username"] === "string"
                ? payload["cognito:username"]
                : "Learner",
          role: resolveRole(groups),
          groups,
          tokenUse,
        });
      }
    );
  });
}

function verifyMockToken(token: string): AuthenticatedUser {
  const config = getConfig();
  if (config.nodeEnv === "production") {
    throw new UnauthorizedError("Mock authentication is disabled in production");
  }
  const decoded = jwt.verify(token, config.mockAuthSecret, { algorithms: ["HS256"] });
  if (!decoded || typeof decoded === "string") {
    throw new UnauthorizedError("Invalid mock authentication token");
  }
  const payload = decoded as Record<string, unknown>;
  const sub = typeof payload.sub === "string" ? payload.sub : "";
  if (!sub) {
    throw new UnauthorizedError("Mock token missing subject claim");
  }
  const groups = Array.isArray(payload.groups)
    ? payload.groups.filter((g): g is string => typeof g === "string")
    : [];
  return {
    userId: sub,
    email: typeof payload.email === "string" ? payload.email : "",
    name: typeof payload.name === "string" ? payload.name : "Developer User",
    role: resolveRole(groups),
    groups,
    tokenUse: "mock",
  };
}

export async function authenticate(req: Request, _res: Response, next: NextFunction): Promise<void> {
  try {
    const authHeader = req.header("authorization");
    if (!authHeader || !authHeader.startsWith("Bearer ")) {
      throw new UnauthorizedError("Missing or malformed Authorization header");
    }

    const token = authHeader.slice(7).trim();
    if (!token) {
      throw new UnauthorizedError("Empty bearer token");
    }

    const config = getConfig();
    if (config.authMode === "mock") {
      req.user = verifyMockToken(token);
      next();
      return;
    }

    if (!config.cognitoUserPoolId) {
      logger.error("Cognito user pool ID is not configured");
      throw new UnauthorizedError("Authentication service not configured");
    }

    req.user = await verifyCognitoToken(token);
    next();
  } catch (error) {
    if (error instanceof UnauthorizedError) {
      next(error);
      return;
    }
    next(new UnauthorizedError("Invalid or expired authentication token"));
  }
}

export function authenticateInternal(req: Request, _res: Response, next: NextFunction): void {
  const config = getConfig();
  const key = req.header("x-internal-api-key") ?? "";
  const expected = config.internalApiKey;
  const matches =
    expected.length > 0 &&
    Buffer.byteLength(key) === Buffer.byteLength(expected) &&
    timingSafeEqual(Buffer.from(key), Buffer.from(expected));
  if (!matches) {
    next(new UnauthorizedError("Invalid internal service credentials", "INVALID_INTERNAL_KEY"));
    return;
  }
  next();
}
