"use client";
import { ApiAccessTokens } from "./ApiAccessTokens";
import { ApiAccessWebhooks } from "./ApiAccessWebhooks";
import { ApiApps } from "./ApiApps";
import { McpConnect } from "./McpConnect";

/** API tokens and outbound webhooks of the organization (owner/admin). Contract: docs/architecture/governance.md. */
export function ApiAccess() {
  return (
    <div className="space-y-5" data-testid="api-access">
      <McpConnect />
      <ApiApps />
      <ApiAccessTokens />
      <ApiAccessWebhooks />
    </div>
  );
}
