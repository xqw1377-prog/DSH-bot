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

/** 审批 BFF：浏览器不持 Gateway Key，也不得提交 decided_by。 */
export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
) {
  if (isDevelopmentEnv() && !actorPrivatePem()) {
    const csrf = assertCsrf(request);
    if (csrf) return csrf;
    const principal = writeActor();
    if ("error" in principal) return principal.error;
    return decideUpstream(request, context, {
      subject_id: principal.actor,
      issuer: "dev://local",
      audience: "dsh-bot-console",
      roles: ["Approver"],
      expires_at: 0,
      authentication_method: "development_mock",
    });
  }

  const resolved = await resolvePrincipal(request);
  if ("error" in resolved) return resolved.error;
  const denied = requireRole(resolved.principal, ["Approver"]);
  if (denied) return denied;
  const csrf = assertCsrf(request);
  if (csrf) return csrf;
  return decideUpstream(request, context, resolved.principal);
}

async function decideUpstream(
  request: Request,
  context: { params: Promise<{ id: string }> },
  principal: Principal,
) {
  const { id } = await context.params;
  const incoming = (await request.json()) as { decision?: string };
  const body = JSON.stringify({ decision: incoming.decision });
  const path = `/v1/approvals/${id}/decide`;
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
    body,
  });
  const text = await upstream.text();
  return new NextResponse(text, {
    status: upstream.status,
    headers: { "Content-Type": "application/json" },
  });
}
