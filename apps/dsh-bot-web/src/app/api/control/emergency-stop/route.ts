import { NextResponse } from "next/server";
import { gatewayHeaders, gatewayUrl } from "@/lib/gateway-bff";
import {
  actorPrivatePem,
  actorWriteHeaders,
  isDevelopmentEnv,
  requireRole,
  resolvePrincipal,
} from "@/lib/identity";
import type { Principal } from "@/lib/identity";
import { assertCsrf, writeActor } from "@/lib/write-guard";

export const dynamic = "force-dynamic";

/** Kill Switch BFF：actor 由服务端签发的 Actor JWT 证明。 */
export async function POST(request: Request) {
  if (isDevelopmentEnv() && !actorPrivatePem()) {
    const csrf = assertCsrf(request);
    if (csrf) return csrf;
    const principal = writeActor();
    if ("error" in principal) return principal.error;
    return emergencyStopUpstream(request, {
      subject_id: principal.actor,
      issuer: "dev://local",
      audience: "dsh-bot-console",
      roles: ["RiskOperator"],
      expires_at: 0,
      authentication_method: "development_mock",
    });
  }

  const resolved = await resolvePrincipal(request);
  if ("error" in resolved) return resolved.error;
  const denied = requireRole(resolved.principal, ["RiskOperator"]);
  if (denied) return denied;
  const csrf = assertCsrf(request);
  if (csrf) return csrf;
  return emergencyStopUpstream(request, resolved.principal);
}

async function emergencyStopUpstream(request: Request, principal: Principal) {
  const incoming = (await request.json()) as {
    market?: string;
    account_id?: string;
  };
  const market = incoming.market === "A_SHARE" ? "A_SHARE" : "CRYPTO";
  const params = new URLSearchParams();
  if (incoming.account_id) params.set("account_id", incoming.account_id);
  const query = params.toString();
  const path = `/v1/markets/${market}/emergency-stop${query ? `?${query}` : ""}`;
  const body = "";
  const extra: Record<string, string> = {};
  if (actorPrivatePem()) {
    const signed = actorWriteHeaders(principal, {
      method: "POST",
      path,
      body,
    });
    if ("error" in signed) return signed.error;
    Object.assign(extra, signed.headers);
  } else if (isDevelopmentEnv()) {
    extra["X-Actor-Id"] = `${principal.issuer} ${principal.subject_id}`;
  } else {
    return NextResponse.json(
      {
        detail:
          "actor assertion fail-closed: DSH_ACTOR_PRIVATE_KEY required in production",
      },
      { status: 503 },
    );
  }
  const upstream = await fetch(`${gatewayUrl()}${path}`, {
    method: "POST",
    headers: gatewayHeaders(extra),
    body: body || undefined,
  });
  const text = await upstream.text();
  return new NextResponse(text, {
    status: upstream.status,
    headers: { "Content-Type": "application/json" },
  });
}
