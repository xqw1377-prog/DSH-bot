import {
  createHash,
  createPrivateKey,
  createSign,
  randomUUID,
} from "node:crypto";
import { readFileSync } from "node:fs";
import { NextResponse } from "next/server";
import type { Principal } from "./types";

const ISS = "dsh-bff";
const AUD = "quant-gateway";
const TTL_SECONDS = 120;

function b64url(raw: Buffer | string): string {
  const buf = typeof raw === "string" ? Buffer.from(raw) : raw;
  return buf.toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

export function actorKid(): string {
  return process.env.DSH_ACTOR_KID?.trim() || "actor-1";
}

function pemFromEnv(inlineKey: string, fileKey: string): string {
  const inline = process.env[inlineKey]?.trim() || "";
  if (inline) return inline.replace(/\\n/g, "\n");
  const file = process.env[fileKey]?.trim();
  if (!file) return "";
  return readFileSync(file, "utf8").trim();
}

export function actorPrivatePem(): string {
  return pemFromEnv("DSH_ACTOR_PRIVATE_KEY", "DSH_ACTOR_PRIVATE_KEY_FILE");
}

export function bodySha256(body: string): string {
  return createHash("sha256").update(body).digest("hex");
}

export function signActorAssertion(input: {
  subject: string;
  roles: string[];
  method: string;
  path: string;
  body: string;
  authTime?: number;
}): string {
  const pem = actorPrivatePem();
  if (!pem) {
    throw new Error("missing DSH_ACTOR_PRIVATE_KEY");
  }
  const now = Math.floor(Date.now() / 1000);
  const requestId = randomUUID();
  const header = b64url(
    JSON.stringify({ alg: "RS256", typ: "JWT", kid: actorKid() }),
  );
  const payload = b64url(
    JSON.stringify({
      iss: ISS,
      aud: AUD,
      sub: input.subject,
      roles: input.roles,
      auth_time: input.authTime ?? now,
      iat: now,
      nbf: now,
      exp: now + TTL_SECONDS,
      jti: `jti-${requestId}`,
      request_id: requestId,
      method: input.method.toUpperCase(),
      path: input.path,
      body_sha256: bodySha256(input.body),
    }),
  );
  const data = `${header}.${payload}`;
  const signer = createSign("RSA-SHA256");
  signer.update(data);
  const signature = signer.sign(createPrivateKey(pem));
  return `${data}.${b64url(signature)}`;
}

export function actorWriteHeaders(
  principal: Principal,
  binding: { method: string; path: string; body: string },
): { headers: Record<string, string> } | { error: NextResponse } {
  const subject = `${principal.issuer} ${principal.subject_id}`;
  try {
    const token = signActorAssertion({
      subject,
      roles: principal.roles,
      method: binding.method,
      path: binding.path,
      body: binding.body,
      authTime: principal.auth_time,
    });
    return { headers: { "X-Actor-Assertion": token } };
  } catch {
    return {
      error: NextResponse.json(
        {
          detail:
            "actor assertion fail-closed: DSH_ACTOR_PRIVATE_KEY required in production",
        },
        { status: 503 },
      ),
    };
  }
}
