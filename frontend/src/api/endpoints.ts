import { apiFetch, setTokens } from "./client";
import type {
  AppNotification,
  Backup,
  Brand,
  DateRange,
  DatabaseOption,
  InspectImportResponse,
  Deployment,
  Domain,
  Environment,
  EnvironmentMetrics,
  EnvironmentSecret,
  DeploymentRegion,
  Invoice,
  LogLine,
  MetricPoint,
  Paginated,
  Plan,
  Project,
  ProjectInvitation,
  ProjectMember,
  ProjectRuntimeConfig,
  ShellConnectInfo,
  ShellTicket,
  SlowRoute,
  SSHKey,
  Stack,
  StackConfig,
} from "./types";

export const auth = {
  signup: (email: string, password: string) =>
    apiFetch<{ id: string; email: string }>(
      "/auth/signup/",
      { method: "POST", body: JSON.stringify({ email, password }) },
      { auth: false }
    ),

  login: async (email: string, password: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/login/",
      { method: "POST", body: JSON.stringify({ email, password }) },
      { auth: false }
    );
    setTokens(data.access, data.refresh);
    return data;
  },

  impersonateExchange: async (code: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/impersonate/exchange/",
      { method: "POST", body: JSON.stringify({ code }) },
      { auth: false }
    );
    setTokens(data.access, data.refresh);
    return data;
  },

  google: async (credential: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/google/",
      { method: "POST", body: JSON.stringify({ credential }) },
      { auth: false }
    );
    setTokens(data.access, data.refresh);
    return data;
  },

  verifyEmail: (token: string) =>
    apiFetch<{ verified: boolean }>(
      "/auth/verify-email/",
      { method: "POST", body: JSON.stringify({ token }) },
      { auth: false }
    ),

  me: () =>
    apiFetch<{ id: string; email: string; email_verified: boolean; workspace_name: string | null }>(
      "/auth/me/"
    ),

  changePassword: (current_password: string, new_password: string) =>
    apiFetch<{ changed: boolean }>("/auth/change-password/", {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    }),

  forgotPassword: (email: string) =>
    apiFetch<{ sent: boolean }>(
      "/auth/forgot-password/",
      { method: "POST", body: JSON.stringify({ email }) },
      { auth: false }
    ),

  resetPassword: (token: string, new_password: string) =>
    apiFetch<{ reset: boolean }>(
      "/auth/reset-password/",
      { method: "POST", body: JSON.stringify({ token, new_password }) },
      { auth: false }
    ),

  requestEmailCode: (email: string) =>
    apiFetch<{ sent: boolean }>(
      "/auth/email-otp/request/",
      { method: "POST", body: JSON.stringify({ email }) },
      { auth: false }
    ),

  verifyEmailCode: async (email: string, code: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/email-otp/verify/",
      { method: "POST", body: JSON.stringify({ email, code }) },
      { auth: false }
    );
    setTokens(data.access, data.refresh);
    return data;
  },
};

export const sshKeys = {
  list: () => apiFetch<Paginated<SSHKey>>("/auth/ssh-keys/"),

  add: (label: string, public_key: string) =>
    apiFetch<SSHKey>("/auth/ssh-keys/", {
      method: "POST",
      body: JSON.stringify({ label, public_key }),
    }),

  remove: (id: string) => apiFetch<void>(`/auth/ssh-keys/${id}/`, { method: "DELETE" }),
};

export const branding = {
  get: () => apiFetch<Brand>("/branding/", {}, { auth: false }),
  stacks: () => apiFetch<{ results: StackConfig[] }>("/branding/stacks/", {}, { auth: false }),
  databases: () => apiFetch<{ results: DatabaseOption[] }>("/branding/databases/", {}, { auth: false }),
  contact: (payload: { name: string; email: string; message: string }) =>
    apiFetch<{ sent: boolean }>("/branding/contact/", { method: "POST", body: JSON.stringify(payload) }, { auth: false }),
};

export const projects = {
  list: () => apiFetch<Paginated<Project>>("/projects/"),

  get: (id: string) => apiFetch<Project>(`/projects/${id}/`),

  create: (payload: {
    name: string;
    stack: string;
    stack_version?: string;
    database?: DatabaseOption["key"];
    plan_id: string;
    billing_period: "monthly" | "annual";
    start_trial: boolean;
    installation_id: string;
    repo_full_name: string;
    default_branch: string;
    region?: string;
    staging_branch: string;
    staging_branches?: string[];
    repo_source?: "imported" | "generated";
    runtime_config?: Partial<ProjectRuntimeConfig>;
  }) => apiFetch<Project>("/projects/", { method: "POST", body: JSON.stringify(payload) }),

  environments: (projectId: string) =>
    apiFetch<Paginated<Environment>>(`/projects/${projectId}/environments/`),

  createDevelopmentEnvironment: (projectId: string, payload: { branch: string; source_branch: string }) =>
    apiFetch<Environment>(`/projects/${projectId}/environments/development/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  createStagingEnvironment: (projectId: string, payload: { branch: string }) =>
    apiFetch<Environment>(`/projects/${projectId}/environments/staging/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  members: (projectId: string) => apiFetch<Paginated<ProjectMember>>(`/projects/${projectId}/members/`),

  invitations: (projectId: string) => apiFetch<Paginated<ProjectInvitation>>(`/projects/${projectId}/invitations/`),

  invite: (projectId: string, payload: { email: string; role: ProjectInvitation["role"] }) =>
    apiFetch<ProjectInvitation>(`/projects/${projectId}/invitations/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  runtimeConfig: (projectId: string) => apiFetch<ProjectRuntimeConfig>(`/projects/${projectId}/runtime-config/`),

  updateRuntimeConfig: (projectId: string, payload: Partial<ProjectRuntimeConfig>) =>
    apiFetch<ProjectRuntimeConfig>(`/projects/${projectId}/runtime-config/`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
};

export const infrastructure = {
  regions: () => apiFetch<Paginated<DeploymentRegion>>("/infrastructure/regions/"),
};

export const environments = {
  deployments: (environmentId: string) =>
    apiFetch<Paginated<Deployment>>(`/environments/${environmentId}/deployments/`),

  deploy: (environmentId: string) =>
    apiFetch<Deployment>(`/environments/${environmentId}/deploy/`, { method: "POST" }),

  logs: (environmentId: string, range: DateRange = "24h", level?: string) =>
    apiFetch<{ lines: LogLine[] }>(
      `/environments/${environmentId}/logs/?range=${range}${level ? `&level=${level}` : ""}`
    ),

  metrics: (environmentId: string) =>
    apiFetch<EnvironmentMetrics>(`/environments/${environmentId}/metrics/`),

  metricsHistory: (environmentId: string, range: DateRange = "24h") =>
    apiFetch<{ points: MetricPoint[] }>(`/environments/${environmentId}/metrics/history/?range=${range}`),

  slowRoutes: (environmentId: string, range: DateRange = "24h") =>
    apiFetch<{ routes: SlowRoute[] }>(`/environments/${environmentId}/metrics/slow-routes/?range=${range}`),

  shellConnect: (environmentId: string) =>
    apiFetch<ShellConnectInfo>(`/environments/${environmentId}/shell/connect/`),

  shellTicket: (environmentId: string) =>
    apiFetch<ShellTicket>(`/environments/${environmentId}/shell/ticket/`, { method: "POST" }),

  connect: (environmentId: string) =>
    apiFetch<{ url: string; sso: boolean }>(`/environments/${environmentId}/connect/`, { method: "POST" }),

  refreshFromProduction: (environmentId: string) =>
    apiFetch<{ refreshed: boolean; neutralized: string[] }>(`/environments/${environmentId}/refresh-from-production/`, {
      method: "POST",
    }),

  move: (environmentId: string, to_kind: "staging" | "development") =>
    apiFetch<Environment>(`/environments/${environmentId}/move/`, {
      method: "POST",
      body: JSON.stringify({ to_kind }),
    }),

  merge: (sourceEnvironmentId: string, targetEnvironmentId: string, strategy: "merge" | "rebase" = "merge") =>
    apiFetch<{ merged: boolean; strategy: string; target_environment_id: string; deployment_id: string }>(`/environments/${sourceEnvironmentId}/merge/`, {
      method: "POST",
      body: JSON.stringify({ target_environment_id: targetEnvironmentId, strategy }),
    }),

  remove: (environmentId: string) => apiFetch<void>(`/environments/${environmentId}/`, { method: "DELETE" }),

  backups: (environmentId: string) =>
    apiFetch<Paginated<Backup>>(`/environments/${environmentId}/backups/`),

  createBackup: (environmentId: string) =>
    apiFetch<Backup>(`/environments/${environmentId}/backups/`, { method: "POST", body: "{}" }),

  downloadBackup: (backupId: string) =>
    apiFetch<{ download_url: string }>(`/environments/backups/${backupId}/download/`),

  restoreBackupToStaging: (backupId: string, targetEnvironmentId: string) =>
    apiFetch<{ restored: boolean; target_environment_id: string }>(`/environments/backups/${backupId}/restore-to-staging/`, {
      method: "POST",
      body: JSON.stringify({ target_environment_id: targetEnvironmentId }),
    }),

  requestRestoreToProduction: (backupId: string, targetEnvironmentId: string) =>
    apiFetch<{ sent: boolean; sent_to: string }>(`/environments/backups/${backupId}/restore-to-production/request/`, {
      method: "POST",
      body: JSON.stringify({ target_environment_id: targetEnvironmentId }),
    }),

  confirmRestoreToProduction: (backupId: string, targetEnvironmentId: string, code: string) =>
    apiFetch<{ restored: boolean; target_environment_id: string }>(`/environments/backups/${backupId}/restore-to-production/confirm/`, {
      method: "POST",
      body: JSON.stringify({ target_environment_id: targetEnvironmentId, code }),
    }),

  inspectDatabaseImport: (environmentId: string, file: File, targetEnvironmentId?: string) => {
    const data = new FormData();
    data.append("file", file);
    if (targetEnvironmentId) data.append("target_environment_id", targetEnvironmentId);
    return apiFetch<InspectImportResponse>(`/environments/${environmentId}/backups/inspect-import/`, {
      method: "POST",
      body: data,
    });
  },

  requestImportToProduction: (environmentId: string, importToken: string, targetEnvironmentId: string) =>
    apiFetch<{ sent: boolean; sent_to: string }>(`/environments/${environmentId}/backups/import-to-production/request/`, {
      method: "POST",
      body: JSON.stringify({ import_token: importToken, target_environment_id: targetEnvironmentId }),
    }),

  executeDatabaseImport: (environmentId: string, importToken: string, targetEnvironmentId: string, code?: string) =>
    apiFetch<{ imported: boolean; target_environment_id: string; backup_id: string }>(`/environments/${environmentId}/backups/import-execute/`, {
      method: "POST",
      body: JSON.stringify({ import_token: importToken, target_environment_id: targetEnvironmentId, code: code || "" }),
    }),

  secrets: (environmentId: string) =>
    apiFetch<Paginated<EnvironmentSecret>>(`/environments/${environmentId}/secrets/`),

  setSecret: (environmentId: string, payload: { key: string; value: string }) =>
    apiFetch<EnvironmentSecret>(`/environments/${environmentId}/secrets/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  removeSecret: (environmentId: string, secretId: string) =>
    apiFetch<void>(`/environments/${environmentId}/secrets/${secretId}/`, { method: "DELETE" }),

  domains: (environmentId: string) =>
    apiFetch<Paginated<Domain>>(`/environments/${environmentId}/domains/`),

  addDomain: (environmentId: string, hostname: string) =>
    apiFetch<Domain>(`/environments/${environmentId}/domains/`, {
      method: "POST",
      body: JSON.stringify({ hostname }),
    }),

  removeDomain: (environmentId: string, domainId: string) =>
    apiFetch<void>(`/environments/${environmentId}/domains/${domainId}/`, { method: "DELETE" }),

  uploadDomainSSL: (environmentId: string, domainId: string, payload: { certificate_pem: string; private_key_pem: string }) =>
    apiFetch<Domain>(`/environments/${environmentId}/domains/${domainId}/ssl/`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  resetDomainSSL: (environmentId: string, domainId: string) =>
    apiFetch<Domain>(`/environments/${environmentId}/domains/${domainId}/ssl/reset/`, { method: "POST" }),
};

export const github = {
  installUrl: () => apiFetch<{ install_url: string }>("/github/install-url/"),

  oauthUrl: () => apiFetch<{ oauth_url: string }>("/github/oauth-url/"),

  callback: (installationId: string) =>
    apiFetch<{ installation_id: string; redirect_url: string }>(`/github/callback/?installation_id=${installationId}`),

  installations: () => apiFetch<{ installation_ids: string[] }>("/github/installations/"),

  repos: (installationId: string) =>
    apiFetch<{ installation_id: string; repos: { full_name: string; default_branch: string; private?: boolean }[] }>(
      `/github/repos/?installation_id=${installationId}`
    ),

  templates: () =>
    apiFetch<{ templates: { stack: string; template_repo: string }[] }>("/github/templates/"),

  createRepo: (payload: { code?: string; access_token?: string; template_repo: string; repo_name: string; private?: boolean }) =>
    apiFetch<{ full_name: string; default_branch: string; html_url?: string }>("/github/create-repo/", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  detectStack: (payload: { repo_full_name: string; branch?: string; default_branch?: string; installation_id?: string }) =>
    apiFetch<{
      detected: boolean;
      stack: Stack;
      version?: string;
      detected_database?: DatabaseOption["key"];
      python_version?: string;
      postgres_version?: string;
      confidence?: string;
      reason?: string;
    }>(
      "/github/detect-stack/",
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
      { auth: false }
    ),
};

export const billing = {
  listPlans: (stack?: string) =>
    apiFetch<Paginated<Plan>>(`/billing/plans/${stack ? `?stack=${stack}` : ""}`),

  listInvoices: () => apiFetch<Paginated<Invoice>>("/billing/invoices/"),

  checkout: (subscriptionId: string) =>
    apiFetch<{ checkout_url: string; provider_session_id: string }>(`/billing/subscriptions/${subscriptionId}/checkout/`, {
      method: "POST",
      body: "{}",
    }),

  changePlan: (subscriptionId: string, planId: string, billingPeriod?: "monthly" | "annual") =>
    apiFetch<{ changed: boolean; checkout_required: boolean; checkout_url?: string; plan_id: string; plan_name: string }>(
      `/billing/subscriptions/${subscriptionId}/change-plan/`,
      {
        method: "PATCH",
        body: JSON.stringify({ plan_id: planId, ...(billingPeriod ? { billing_period: billingPeriod } : {}) }),
      }
    ),

  updateAddOns: (subscriptionId: string, extraRamGb: number, extraStorageGb: number) =>
    apiFetch<{ extra_ram_gb: number; extra_storage_gb: number; extra_ram_gb_monthly_cents: number; extra_storage_gb_monthly_cents: number; charged_cents: number }>(
      `/billing/subscriptions/${subscriptionId}/add-ons/`,
      {
        method: "PATCH",
        body: JSON.stringify({ extra_ram_gb: extraRamGb, extra_storage_gb: extraStorageGb }),
      }
    ),
};

export const notifications = {
  list: (projectId?: string) =>
    apiFetch<Paginated<AppNotification>>(`/notifications/${projectId ? `?project_id=${projectId}` : ""}`),

  unreadCount: () => apiFetch<{ unread_count: number }>("/notifications/unread-count/"),

  markRead: (id: string) => apiFetch<AppNotification>(`/notifications/${id}/read/`, { method: "POST" }),

  markAllRead: (projectId?: string) =>
    apiFetch<{ marked: boolean }>(`/notifications/read-all/${projectId ? `?project_id=${projectId}` : ""}`, { method: "POST" }),
};
