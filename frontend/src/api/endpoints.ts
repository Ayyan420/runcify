import { apiFetch, downloadFile, setTokens } from "./client";
import type {
  Commit,
  AppNotification,
  Backup,
  Brand,
  DateRange,
  DatabaseOption,
  InspectImportResponse,
  Deployment,
  Domain,
  Environment,
  EnterpriseInfo,
  CustomRole,
  EnvironmentMetrics,
  EnvironmentSecret,
  DeploymentRegion,
  CustomInvoice,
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
  SupportTicket,
  UptimeSummary,
  AlertRule,
  ManualMethod,
  ManualPayment,
} from "./types";

export const auth = {
  signup: (email: string, password: string) =>
    apiFetch<{ id: string; email: string }>(
      "/auth/signup/",
      { method: "POST", body: JSON.stringify({ email, password }) },
      { auth: false }
    ),

  login: async (email: string, password: string, totp_code?: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/login/",
      { method: "POST", body: JSON.stringify({ email, password, totp_code }) },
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

  githubUrl: () => apiFetch<{ url: string }>("/auth/github/url/", {}, { auth: false }),

  github: async (code: string, state: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/github/",
      { method: "POST", body: JSON.stringify({ code, state }) },
      { auth: false }
    );
    setTokens(data.access, data.refresh);
    return data;
  },

  /** Second step of Google/GitHub sign-in for accounts with two-factor on. */
  ssoTwoFactor: async (pending_token: string, totp_code: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/sso/2fa/",
      { method: "POST", body: JSON.stringify({ pending_token, totp_code }) },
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

  resendVerification: () => apiFetch<{ sent?: boolean; verified?: boolean }>("/auth/verify-email/resend/", { method: "POST" }),

  me: () =>
    apiFetch<{ id: string; email: string; first_name?: string; last_name?: string; avatar?: string; email_verified: boolean; must_confirm_email?: boolean; workspace_name: string | null; is_staff?: boolean }>(
      "/auth/me/"
    ),

  setAvatar: (file: File) => {
    const data = new FormData();
    data.append("file", file);
    return apiFetch<{ avatar: string }>("/auth/me/avatar/", { method: "POST", body: data });
  },
  removeAvatar: () => apiFetch<{ avatar: string }>("/auth/me/avatar/", { method: "DELETE" }),
  updateProfile: (first_name: string, last_name: string) =>
    apiFetch<{ first_name: string; last_name: string }>("/auth/me/", {
      method: "PATCH",
      body: JSON.stringify({ first_name, last_name }),
    }),

  changePassword: (current_password: string, new_password: string) =>
    apiFetch<{ changed: boolean; access: string; refresh: string }>("/auth/change-password/", {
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

  verifyEmailCode: async (email: string, code: string, totp_code?: string) => {
    const data = await apiFetch<{ access: string; refresh: string }>(
      "/auth/email-otp/verify/",
      { method: "POST", body: JSON.stringify({ email, code, totp_code }) },
      { auth: false }
    );
    setTokens(data.access, data.refresh);
    return data;
  },
};

export const bankTransfer = {
  methods: () => apiFetch<ManualMethod[]>("/billing/manual/methods/"),
  mine: () => apiFetch<ManualPayment[]>("/billing/manual/payments/"),
  quote: (subscriptionId: string, months: number) =>
    apiFetch<{ amount_cents: number }>(`/billing/subscriptions/${subscriptionId}/manual-quote/?months=${months}`),
  submit: (subscriptionId: string, form: FormData) =>
    apiFetch<ManualPayment>(`/billing/subscriptions/${subscriptionId}/manual-payment/`, { method: "POST", body: form }),
  cancel: (id: string) => apiFetch<ManualPayment>(`/billing/manual/payments/${id}/cancel/`, { method: "POST" }),
};

export const support = {
  list: () => apiFetch<Paginated<SupportTicket>>("/support/tickets/"),
  get: (id: string) => apiFetch<SupportTicket>(`/support/tickets/${id}/`),
  open: (payload: { subject: string; message: string; priority: string; category?: string; project?: string | null }, files: File[] = []) => {
    const form = new FormData();
    Object.entries(payload).forEach(([k, v]) => v != null && form.set(k, String(v)));
    files.forEach((f) => form.append("files", f));
    return apiFetch<SupportTicket>("/support/tickets/", { method: "POST", body: form });
  },
  reply: (id: string, body: string, files: File[] = []) => {
    const form = new FormData();
    form.set("body", body);
    files.forEach((f) => form.append("files", f));
    return apiFetch<SupportTicket>(`/support/tickets/${id}/reply/`, { method: "POST", body: form });
  },
  rate: (id: string, rating: number, comment = "") =>
    apiFetch<SupportTicket>(`/support/tickets/${id}/rate/`, { method: "POST", body: JSON.stringify({ rating, comment }) }),
  close: (id: string, rating?: number) =>
    apiFetch<SupportTicket>(`/support/tickets/${id}/close/`, { method: "POST", body: JSON.stringify({ rating }) }),
};

export const twoFactor = {
  status: () => apiFetch<{ enabled: boolean; recovery_codes_left: number }>("/auth/2fa/"),
  setup: () => apiFetch<{ secret: string; uri: string; qr_code: string }>("/auth/2fa/setup/", { method: "POST" }),
  confirm: (code: string) =>
    apiFetch<{ enabled: boolean; recovery_codes: string[] }>("/auth/2fa/confirm/", {
      method: "POST",
      body: JSON.stringify({ code }),
    }),
  disable: (password: string, code: string) =>
    apiFetch<{ enabled: boolean }>("/auth/2fa/disable/", { method: "POST", body: JSON.stringify({ password, code }) }),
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

  roles: () => apiFetch<CustomRole[]>("/projects/roles/"),
  createRole: (payload: { name: string; base_role: string; production_access: boolean; description?: string }) =>
    apiFetch<CustomRole>("/projects/roles/", { method: "POST", body: JSON.stringify(payload) }),
  deleteRole: (id: string) => apiFetch<void>(`/projects/roles/${id}/`, { method: "DELETE" }),
  setMemberRole: (projectId: string, memberId: string, custom_role_id: string | null) =>
    apiFetch<{ role: string }>(`/projects/${projectId}/members/${memberId}/`, { method: "PATCH", body: JSON.stringify({ custom_role_id }) }),
  versionInfo: (id: string) => apiFetch<{ stack: string; version: string; options: string[]; locked: string }>(`/projects/${id}/version/`),
  setVersion: (id: string, stack_version: string) => apiFetch<{ message: string }>(`/projects/${id}/version/`, { method: "PATCH", body: JSON.stringify({ stack_version }) }),
  roleMatrix: () => apiFetch<{ roles: { key: string; label: string; summary: string }[]; capabilities: { label: string; note: string; roles: string[] }[] }>("/projects/role-matrix/"),
  features: (id: string) => apiFetch<{ stack: string; plan: string; role: string; results: { group: string; title: string; text: string; enabled: boolean; why: string }[] }>(`/projects/${id}/features/`),
  revision: (id: string) => apiFetch<{ pinned: boolean; image: string; commit: string; message: string; deployed: string | null }>(`/projects/${id}/revision/`),
  setRevision: (id: string, pinned: boolean) => apiFetch<{ pinned: boolean }>(`/projects/${id}/revision/`, { method: "POST", body: JSON.stringify({ pinned }) }),
  region: (id: string) => apiFetch<{ region: string; dedicated: boolean; regions: { code: string; label: string; available: boolean; current: boolean }[] }>(`/projects/${id}/region/`),
  setRegion: (id: string, region: string) => apiFetch<Started>(`/projects/${id}/region/`, { method: "POST", body: JSON.stringify({ region }) }),
  branches: (id: string) => apiFetch<{ branches: string[]; connected: boolean; error?: string }>(`/projects/${id}/branches/`),
  webhooks: (id: string) => apiFetch<{ webhooks: Webhook[] }>(`/projects/${id}/webhooks/`),
  addWebhook: (id: string, kind: string, url: string, label: string) => apiFetch<Webhook>(`/projects/${id}/webhooks/`, { method: "POST", body: JSON.stringify({ kind, url, label }) }),
  setWebhook: (id: string, hook: string, enabled: boolean) => apiFetch<Webhook>(`/projects/${id}/webhooks/${hook}/`, { method: "PATCH", body: JSON.stringify({ enabled }) }),
  removeWebhook: (id: string, hook: string) => apiFetch<void>(`/projects/${id}/webhooks/${hook}/`, { method: "DELETE" }),
  testWebhook: (id: string, hook: string) => apiFetch<Webhook>(`/projects/${id}/webhooks/${hook}/test/`, { method: "POST" }),
  stagingAccess: (id: string) => apiFetch<{ restrict: boolean; members: { user_id: string; email: string; role: string; allowed: boolean }[] }>(`/projects/${id}/staging-access/`),
  setStagingAccess: (id: string, restrict: boolean, user_ids: string[]) => apiFetch<{ restrict: boolean }>(`/projects/${id}/staging-access/`, { method: "POST", body: JSON.stringify({ restrict, user_ids }) }),
  collaborators: (id: string) => apiFetch<{ connected: boolean; repo?: string; error: string; results: { username: string; permission: "push" | "pull"; state: "added" | "invited"; avatar: string }[] }>(`/projects/${id}/github-collaborators/`),
  addCollaborator: (id: string, username: string, permission: "push" | "pull") => apiFetch<{ state: string }>(`/projects/${id}/github-collaborators/`, { method: "POST", body: JSON.stringify({ username, permission }) }),
  removeCollaborator: (id: string, username: string) => apiFetch<void>(`/projects/${id}/github-collaborators/${encodeURIComponent(username)}/`, { method: "DELETE" }),
  githubUsers: (id: string, q: string) => apiFetch<{ results: { login: string; avatar: string }[] }>(`/projects/${id}/github-users/?q=${encodeURIComponent(q)}`),
  stagingPrefix: (id: string) => apiFetch<{ prefix: string; effective: string; example: string }>(`/projects/${id}/staging-prefix/`),
  setStagingPrefix: (id: string, prefix: string) => apiFetch<{ prefix: string; effective: string; example: string; message: string }>(`/projects/${id}/staging-prefix/`, { method: "POST", body: JSON.stringify({ prefix }) }),
  setAddress: (id: string, environment_id: string, label: string) =>
    apiFetch<{ hostname: string; message: string }>(`/projects/${id}/address/`, { method: "POST", body: JSON.stringify({ environment_id, label }) }),
  githubStatus: (id: string) =>
    apiFetch<{ connected: boolean; repo?: string; branch?: string; manual?: boolean; access?: "ok" | "failed" | "unknown"; detail?: string; last_webhook_at?: string | null }>(`/projects/${id}/github-status/`),
  enterpriseAvailability: () => apiFetch<{ platform: boolean; own_allowed: boolean }>("/projects/enterprise-availability/"),
  enterprise: (id: string) => apiFetch<EnterpriseInfo>(`/projects/${id}/enterprise/`),
  saveEnterprise: (id: string, payload: { enterprise_repo: string; enterprise_branch: string; enterprise_token?: string }) =>
    apiFetch<EnterpriseInfo>(`/projects/${id}/enterprise/`, { method: "PATCH", body: JSON.stringify(payload) }),

  requestDelete: (id: string) => apiFetch<{ sent: boolean }>(`/projects/${id}/delete-request/`, { method: "POST" }),
  remove: (id: string, project_name: string, code: string) =>
    apiFetch<void>(`/projects/${id}/`, { method: "DELETE", body: JSON.stringify({ project_name, code }) }),
  leave: (id: string) => apiFetch<void>(`/projects/${id}/leave/`, { method: "POST", body: JSON.stringify({ confirm: "yes" }) }),

  clone: (id: string, choice: { name?: string; stack_version?: string; backup_id?: string }) =>
    apiFetch<Project>(`/projects/${id}/clone/`, { method: "POST", body: JSON.stringify(choice) }),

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
    edition?: "community" | "enterprise";
    enterprise_confirmed?: boolean;
    enterprise_repo?: string;
    enterprise_branch?: string;
    enterprise_token?: string;
  }) => apiFetch<Project>("/projects/", { method: "POST", body: JSON.stringify(payload) }),

  // Every environment of the project, following the cursor so 100+ development branches all arrive.
  environments: async (projectId: string): Promise<Paginated<Environment>> => {
    let page = await apiFetch<Paginated<Environment>>(`/projects/${projectId}/environments/?page_size=500`);
    const all = [...page.results];
    for (let guard = 0; page.next && guard < 20; guard++) {
      const path = page.next.replace(/^https?:\/\/[^/]+(\/api)?/, "");
      page = await apiFetch<Paginated<Environment>>(path);
      all.push(...page.results);
    }
    return { ...page, results: all, next: null };
  },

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

  invitationPreview: (token: string) =>
    apiFetch<{ project_name: string; role: string; role_label: string; invited_by: string; email: string; expires_at: string; expired: boolean; accepted: boolean; has_account: boolean }>(
      `/projects/invitations/preview/?token=${encodeURIComponent(token)}`, {}, { auth: false }),
  acceptInvitation: (token: string) =>
    apiFetch<{ accepted: boolean; project_id: string }>("/projects/invitations/accept/", { method: "POST", body: JSON.stringify({ token }) }),
  invitations: (projectId: string) => apiFetch<Paginated<ProjectInvitation>>(`/projects/${projectId}/invitations/`),

  removeMember: (projectId: string, memberId: string) =>
    apiFetch<{ removed: boolean; github: string }>(`/projects/${projectId}/members/${memberId}/`, { method: "DELETE" }),

  setMemberGithub: (projectId: string, memberId: string, githubUsername: string) =>
    apiFetch<{ github_username: string; github_state: string }>(`/projects/${projectId}/members/${memberId}/`, {
      method: "PATCH",
      body: JSON.stringify({ github_username: githubUsername }),
    }),

  invite: (projectId: string, payload: { email: string; role: ProjectInvitation["role"]; github_username?: string }) =>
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
  dnsInfo: (environmentId: string) => apiFetch<{ target: string; server_ip: string }>(`/environments/${environmentId}/dns-info/`),
  verifyDomain: (environmentId: string, domainId: string) => apiFetch<Domain>(`/environments/${environmentId}/domains/${domainId}/verify/`, { method: "POST" }),
  keepAwake: (environmentId: string, value: boolean) => apiFetch<{ keep_awake: boolean }>(`/environments/${environmentId}/keep-awake/`, { method: "POST", body: JSON.stringify({ value }) }),
  changeBranch: (environmentId: string, branch: string) => apiFetch<{ branch: string; message: string }>(`/environments/${environmentId}/branch/`, { method: "POST", body: JSON.stringify({ branch }) }),
  backupAccess: (projectId: string) =>
    apiFetch<{ level: "all" | "some" | "none"; requests: { id: string; message: string; status: string; status_label: string; reply: string; created_at: string }[] }>(
      `/environments/backup-access/${projectId}/`
    ),

  requestBackupAccess: (projectId: string, message: string) =>
    apiFetch<{ id: string; status: string }>(`/environments/backup-access/${projectId}/`, { method: "POST", body: JSON.stringify({ message }) }),

  deployments: (environmentId: string, query: { page?: number; status?: string; q?: string } = {}) =>
    apiFetch<Paginated<Deployment> & { count: number }>(`/environments/${environmentId}/deployments/?page=${query.page ?? 1}&status=${query.status ?? ""}&q=${encodeURIComponent(query.q ?? "")}`),

  commits: (environmentId: string, page = 1) =>
    apiFetch<{ commits: Commit[]; more: boolean; live: string }>(`/environments/${environmentId}/commits/?page=${page}`),

  returnTo: (environmentId: string, deploymentId: string) =>
    apiFetch<Deployment>(`/environments/${environmentId}/deployments/${deploymentId}/return/`, { method: "POST" }),

  outgoingMail: (environmentId: string, value: boolean) =>
    apiFetch<{ allow_outgoing_mail: boolean; message: string }>(`/environments/${environmentId}/outgoing-mail/`, { method: "POST", body: JSON.stringify({ value }) }),

  uptime: (environmentId: string, range = "24h") =>
    apiFetch<UptimeSummary>(`/environments/${environmentId}/uptime/?range=${range}`),
  alertRules: (environmentId: string) => apiFetch<AlertRule[]>(`/environments/${environmentId}/alert-rules/`),
  saveAlertRule: (environmentId: string, rule: { metric: string; threshold: number; enabled?: boolean }) =>
    apiFetch<AlertRule>(`/environments/${environmentId}/alert-rules/`, { method: "POST", body: JSON.stringify(rule) }),
  deleteAlertRule: (environmentId: string, ruleId: string) =>
    apiFetch<void>(`/environments/${environmentId}/alert-rules/${ruleId}/`, { method: "DELETE" }),

  buildLog: (environmentId: string, offset = 0) =>
    apiFetch<{ lines: string[]; next_offset: number; done: boolean; ok: boolean | null; active: boolean }>(
      `/environments/${environmentId}/build-log/?offset=${offset}`
    ),

  sleep: (environmentId: string) => apiFetch<{ status: string }>(`/environments/${environmentId}/sleep/`, { method: "POST" }),
  copyData: (environmentId: string, source: string) => apiFetch<{ copied: boolean } & Started>(`/environments/${environmentId}/copy-data/`, { method: "POST", body: JSON.stringify({ source_environment_id: source }) }),
  restart: (environmentId: string) => apiFetch<{ status: string }>(`/environments/${environmentId}/restart/`, { method: "POST" }),
  wake: (environmentId: string) => apiFetch<{ status: string }>(`/environments/${environmentId}/wake/`, { method: "POST" }),

  deploy: (environmentId: string, commit = "") =>
    apiFetch<Deployment>(`/environments/${environmentId}/deploy/`, { method: "POST", body: JSON.stringify(commit ? { commit } : {}) }),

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
    apiFetch<{ refreshed: boolean; neutralized: string[] } & Started>(`/environments/${environmentId}/refresh-from-production/`, {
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
    apiFetch<Partial<Backup> & Started>(`/environments/${environmentId}/backups/`, { method: "POST", body: "{}" }),

  downloadBackup: (backupId: string) =>
    downloadFile(`/environments/backups/${backupId}/download/`, "backup.zip"),

  restoreBackupToStaging: (backupId: string, targetEnvironmentId: string) =>
    apiFetch<{ restored: boolean; target_environment_id: string } & Started>(`/environments/backups/${backupId}/restore-to-staging/`, {
      method: "POST",
      body: JSON.stringify({ target_environment_id: targetEnvironmentId }),
    }),

  requestRestoreToProduction: (backupId: string, targetEnvironmentId: string) =>
    apiFetch<{ sent: boolean; sent_to: string }>(`/environments/backups/${backupId}/restore-to-production/request/`, {
      method: "POST",
      body: JSON.stringify({ target_environment_id: targetEnvironmentId }),
    }),

  confirmRestoreToProduction: (backupId: string, targetEnvironmentId: string, code: string) =>
    apiFetch<{ restored: boolean; target_environment_id: string } & Started>(`/environments/backups/${backupId}/restore-to-production/confirm/`, {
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

  /** Sends a big dump in 2 MB pieces (resumable by the server, retried here) and reports progress 0..1. */
  uploadDatabaseImport: async (
    environmentId: string,
    file: File,
    targetEnvironmentId?: string,
    onProgress?: (fraction: number) => void,
  ) => {
    const base = `/environments/${environmentId}/backups/upload/`;
    const start = await apiFetch<{ upload_id: string; chunk_size: number }>(base, {
      method: "POST",
      body: JSON.stringify({ filename: file.name, size: file.size, target_environment_id: targetEnvironmentId ?? "" }),
    });
    const pieces = Math.max(1, Math.ceil(file.size / start.chunk_size));
    for (let i = 0; i < pieces; i++) {
      const blob = file.slice(i * start.chunk_size, (i + 1) * start.chunk_size);
      let attempt = 0;
      for (;;) {
        try {
          await apiFetch(`${base}${start.upload_id}/?index=${i}`, {
            method: "PUT",
            body: blob,
            headers: { "Content-Type": "application/octet-stream" },
          });
          break;
        } catch (err) {
          if (++attempt >= 4) throw err;
          await new Promise((r) => setTimeout(r, 800 * attempt));
        }
      }
      onProgress?.((i + 1) / pieces);
    }
    return apiFetch<InspectImportResponse>(`${base}${start.upload_id}/finish/`, { method: "POST" });
  },

  requestImportToProduction: (environmentId: string, importToken: string, targetEnvironmentId: string) =>
    apiFetch<{ sent: boolean; sent_to: string }>(`/environments/${environmentId}/backups/import-to-production/request/`, {
      method: "POST",
      body: JSON.stringify({ import_token: importToken, target_environment_id: targetEnvironmentId }),
    }),

  executeDatabaseImport: (environmentId: string, importToken: string, targetEnvironmentId: string, code?: string) =>
    apiFetch<{ imported: boolean; target_environment_id: string; backup_id: string } & Started>(`/environments/${environmentId}/backups/import-execute/`, {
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

  installations: () => apiFetch<{ installations: { id: string; account: string }[] }>("/github/installations/"),

  repos: (installationId: string) =>
    apiFetch<{ installation_id: string; repos: { full_name: string; default_branch: string; private?: boolean }[] }>(
      `/github/repos/?installation_id=${installationId}`
    ),

  templates: () =>
    apiFetch<{ templates: { stack: string; template_repo: string }[] }>("/github/templates/"),

  connect: (code: string, state: string) =>
    apiFetch<{ owners: string[]; handle: string; installations: { id: string; account: string }[] }>("/github/owners/", { method: "POST", body: JSON.stringify({ code, state }) }),

  createRepo: (payload: { handle: string; owner?: string; template_repo: string; repo_name: string; private?: boolean }) =>
    apiFetch<{ full_name: string; default_branch: string; html_url?: string; installation_id: string }>("/github/create-repo/", {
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

  listCustomInvoices: () => apiFetch<{ results: CustomInvoice[]; card_available?: boolean }>("/billing/custom-invoices/"),
  payCustomInvoice: (id: string) => apiFetch<{ checkout_url: string }>(`/billing/custom-invoices/${id}/pay/`, { method: "POST" }),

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

  preferences: () => apiFetch<{ kind: string; label: string; email: boolean }[]>("/notifications/preferences/"),

  setPreference: (kind: string, email: boolean) =>
    apiFetch<{ kind: string; label: string; email: boolean }[]>("/notifications/preferences/", { method: "PUT", body: JSON.stringify({ kind, email }) }),
};


export interface OpsCheck { severity: "fix" | "note" | "ok"; title: string; detail: string; fix: string; url: string }
export const operator = {
  overview: () => apiFetch<{ numbers: Record<string, any>; health: OpsCheck[]; needs_attention: number }>("/operator/overview/"),
  users: (q = "") => apiFetch<{ results: any[] }>(`/operator/users/?q=${encodeURIComponent(q)}`),
  projects: (status = "", q = "") => apiFetch<{ results: any[] }>(`/operator/projects/?status=${encodeURIComponent(status)}&q=${encodeURIComponent(q)}`),
  billing: () => apiFetch<any>("/operator/billing/"),
  servers: () => apiFetch<{ results: any[] }>("/operator/servers/"),
  audit: (q = "") => apiFetch<{ results: any[] }>(`/operator/audit/?q=${encodeURIComponent(q)}`),
  projectDetail: (id: string) => apiFetch<any>(`/operator/projects/${id}/`),
  envAction: (projectId: string, envId: string, action: "start" | "stop" | "redeploy") =>
    apiFetch<{ status: string }>(`/operator/projects/${projectId}/env/${envId}/${action}/`, { method: "POST" }),
  extendTrial: (projectId: string, days: number) => apiFetch<any>(`/operator/projects/${projectId}/trial/`, { method: "POST", body: JSON.stringify({ days }) }),
  deleteProjectRequest: (projectId: string) => apiFetch<{ sent: boolean }>(`/operator/projects/${projectId}/delete/request/`, { method: "POST" }),
  deleteProject: (projectId: string, project_name: string, code: string, reason: string) =>
    apiFetch<{ deleted: boolean }>(`/operator/projects/${projectId}/delete/`, { method: "POST", body: JSON.stringify({ project_name, code, reason }) }),
  serverPower: (id: string, on: boolean, force = false) => apiFetch<{ status: string }>(`/operator/servers/${id}/power/`, { method: "POST", body: JSON.stringify({ on, force }) }),
  impersonateProject: (projectId: string) => apiFetch<{ url: string }>(`/operator/projects/${projectId}/impersonate/`, { method: "POST" }),
  userDetail: (id: string) => apiFetch<any>(`/operator/users/${id}/`),
  impersonateUser: (id: string) => apiFetch<{ url: string }>(`/operator/users/${id}/impersonate/`, { method: "POST" }),
  userDeleteBlockers: (id: string) => apiFetch<{ blockers: string[] }>(`/operator/users/${id}/delete/`),
  deleteUser: (id: string, email: string) => apiFetch<{ deleted: boolean }>(`/operator/users/${id}/delete/`, { method: "POST", body: JSON.stringify({ email }) }),
  setUserActive: (id: string, active: boolean) => apiFetch<{ is_active: boolean }>(`/operator/users/${id}/active/`, { method: "POST", body: JSON.stringify({ active }) }),
  payments: (status = "pending") => apiFetch<{ results: any[] }>(`/operator/payments/?status=${status}`),
  paymentAction: (id: string, action: "approve" | "reject", note = "") => apiFetch<{ status: string }>(`/operator/payments/${id}/${action}/`, { method: "POST", body: JSON.stringify({ note }) }),
  serverAction: (id: string, action: "drain" | "resume" | "clean") => apiFetch<{ message: string }>(`/operator/servers/${id}/${action}/`, { method: "POST" }),
  serverRegion: (id: string, region: string) => apiFetch<{ region: string }>(`/operator/servers/${id}/region/`, { method: "POST", body: JSON.stringify({ region }) }),
  environmentSize: (projectId: string, envId: string, ram_mb: string, cpu: string) =>
    apiFetch<{ message: string }>(`/operator/projects/${projectId}/env/${envId}/size/`, { method: "POST", body: JSON.stringify({ ram_mb, cpu }) }),
  dnsRecords: () => apiFetch<{ results: any[] }>("/operator/dns/"),
  dnsAction: (action: "test" | "sync") => apiFetch<{ message: string }>("/operator/dns/", { method: "POST", body: JSON.stringify({ action }) }),
  logs: (q: { process?: string; level?: string; q?: string }) => apiFetch<{ results: any[] }>(`/operator/logs/?process=${q.process ?? ""}&level=${q.level ?? ""}&q=${encodeURIComponent(q.q ?? "")}`),
  contactMessages: (status = "open") => apiFetch<{ results: any[] }>(`/operator/contact/?status=${status}`),
  answerContact: (id: string, body: string) => apiFetch<unknown>(`/operator/contact/${id}/`, { method: "POST", body: JSON.stringify(body ? { body } : { handled: true }) }),
  testEmail: () => apiFetch<{ sent: boolean; message: string }>("/operator/test-email/", { method: "POST" }),
  setProjectVersion: (id: string, stack_version: string) => apiFetch<{ message: string }>(`/operator/projects/${id}/version/`, { method: "POST", body: JSON.stringify({ stack_version }) }),
  notify: (p: { audience: string; emails?: string; title: string; message: string; level: string; link: string; send_email: boolean }) =>
    apiFetch<{ people: number; bells: number; emailed: number; email_failed: number }>("/operator/notify/", { method: "POST", body: JSON.stringify(p) }),
  broadcasts: () => apiFetch<{ results: any[] }>("/operator/notify/"),
  backupRequests: (status = "pending") => apiFetch<{ results: any[] }>(`/operator/backup-requests/?status=${status}`),
  replyBackupRequest: (id: string, action: "grant" | "decline", reply = "") => apiFetch<{ status: string }>(`/operator/backup-requests/${id}/reply/`, { method: "POST", body: JSON.stringify({ action, reply }) }),
  invoices: (q: { status?: string; q?: string; days?: number }) => apiFetch<{ results: any[]; paid_cents: number }>(`/operator/invoices/?status=${q.status ?? ""}&q=${encodeURIComponent(q.q ?? "")}&days=${q.days ?? 0}`),
  createInvoice: (p: { customer: string; title: string; note?: string; due_date?: string; send: boolean; lines: { description: string; quantity: number; unit_price: string }[] }) =>
    apiFetch<{ number: string; amount_cents: number; sent: boolean }>("/operator/invoices/", { method: "POST", body: JSON.stringify(p) }),
  infrastructure: (range = "24h") => apiFetch<any>(`/operator/infrastructure/?range=${range}`),
  tickets: (status = "open") => apiFetch<{ results: any[] }>(`/operator/tickets/?status=${status}`),
  ticket: (id: string) => apiFetch<any>(`/operator/tickets/${id}/`),
  replyTicket: (id: string, body: string, close: boolean, internal = false) => apiFetch<{ status: string }>(`/operator/tickets/${id}/reply/`, { method: "POST", body: JSON.stringify({ body, close, internal }) }),
  assignTicket: (id: string, assigned_to: string) => apiFetch<{ assigned_to: string }>(`/operator/tickets/${id}/assign/`, { method: "POST", body: JSON.stringify({ assigned_to }) }),
};

export interface Webhook { id: string; kind: "slack" | "discord" | "generic"; label: string; enabled: boolean; host: string; last_status: string; last_sent_at: string | null }

/** Long work answers at once with started=true when it goes on in the background. */
export interface Started { started?: boolean; message?: string }
