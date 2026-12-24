// Mirrors docs/dev/03-data-model.md and docs/dev/04-api-reference.md shapes.

export interface SocialLink {
  platform: "linkedin" | "github" | "facebook" | "x" | "instagram" | "youtube" | "other";
  label: string;
  url: string;
}

export interface TeamMember {
  name: string;
  role_title: string;
  bio: string;
  linkedin_url: string;
  github_url: string;
  portfolio_url: string;
  photo_url: string;
}

export interface Brand {
  product_name: string;
  logo_url: string;
  favicon_url: string;
  primary_color: string;
  support_email: string;
  default_environment_domain: string;
  google_oauth_enabled: boolean;
  google_oauth_client_id: string;
  currency_code: string;
  trial_days: number;
  github_login_enabled: boolean;
  hero_title: string;
  hero_subtitle: string;
  faqs: { q: string; a: string }[];
  page_seo: Record<string, { title: string; description: string; hidden: boolean }>;
  help_articles: { slug: string; title: string; body: string }[];
  features: { icon: string; title: string; text: string; wide: boolean; tags: string[] }[];
  comparison: { names: string[]; rows: { feature: string; detail: string; ours: boolean | string; others: (boolean | string)[] }[] };
  seo_title: string;
  seo_description: string;
  seo_keywords: string;
  site_url?: string;
  console_url?: string;
  google_analytics_id?: string;
  google_tag_manager_id?: string;
  meta_pixel_id?: string;
  seo_og_image_url: string;
  social_links: SocialLink[];
  footer_links: { group: string; label: string; url: string; new_tab: boolean }[];
  footer_tagline: string;
  copyright_name: string;
  seo_twitter_handle: string;
  team_kicker: string;
  team_title: string;
  team_intro: string;
  contact_kicker: string;
  contact_title: string;
  contact_intro: string;
  contact_response_text: string;
  contact_enterprise_title: string;
  contact_enterprise_text: string;
  team_members: TeamMember[];
  terms_of_service: string;
  privacy_policy: string;
}

export interface StackConfig {
  logo_url?: string;
  regions?: string[];
  staff_only?: boolean;
  stack: Stack;
  label: string;
  subtitle: string;
  versions: string[];
  allowed_database_keys: DatabaseOption["key"][];
  default_database_key: DatabaseOption["key"] | "";
  is_active: boolean;
}

export interface DatabaseOption {
  key: "none" | "postgres" | "mysql" | "mariadb" | "mongodb" | "valkey" | "minio" | "external";
  label: string;
  description: string;
  supported_stacks: Stack[];
  is_active: boolean;
}

export interface Plan {
  id: string;
  name: string;
  is_featured?: boolean;
  features_text?: string;
  allow_trial?: boolean;
  dev_instances_allowed?: boolean;
  region_codes?: string[];
  /** The whole price in one region: { code: [monthly, annual] } */
  region_prices?: Record<string, [number, number]>;
  staff_only?: boolean;
  stack: "any" | Stack;
  production_cpu: string;
  production_ram_mb: number;
  production_workers: number;
  staging_cpu: string;
  staging_ram_mb: number;
  storage_gb: number;
  included_staging_count: number;
  backup_retention_daily: number;
  backup_retention_weekly: number;
  scheduled_backups_per_day: number;
  requires_dedicated_server: boolean;
  max_extra_ram_gb: number;
  max_extra_storage_gb: number;
  max_extra_staging_count: number;
  price_monthly_cents: number;
  price_annual_cents: number;
  currency_code: string;
  extra_staging_monthly_cents: number;
  extra_staging_annual_cents: number;
  extra_storage_gb_monthly_cents: number;
  extra_ram_gb_monthly_cents: number;
}

export type SubscriptionStatus =
  | "trialing"
  | "awaiting_payment"
  | "active"
  | "past_due"
  | "grace"
  | "suspended"
  | "expired"
  | "cancelled";

export interface Subscription {
  id: string;
  plan: Plan;
  status: SubscriptionStatus;
  billing_period: "monthly" | "annual";
  trial_ends_at: string | null;
  current_period_end: string | null;
  extra_staging_count: number;
  extra_storage_gb: number;
  extra_ram_gb: number;
  /** Plan, add-ons and region together, for one billing period. */
  total_cents: number;
  monthly_cents: number;
  region_code: string;
  region_surcharge_cents: number;
}

export type Stack = "odoo" | "node" | "python_django" | "python_fastapi" | "python_flask" | "dockerfile";

export interface Project {
  id: string;
  name: string;
  stack: Stack;
  stack_label?: string;
  stack_version: string;
  edition?: "community" | "enterprise";
  database: DatabaseOption["key"];
  created_at: string;
  subscription: Subscription | null;
  runtime_config: ProjectRuntimeConfig | null;
  current_user_role: "owner" | "manager" | "admin" | "developer" | "tester" | "billing_viewer" | "viewer" | null;
  github_repo_full_name: string;
  github_repo_url: string;
  /** While the project's own server is being made: "preparing" or "delayed". */
  server_setup?: "" | "preparing" | "delayed";
}

export interface ProjectRuntimeConfig {
  root_directory: string;
  install_command: string;
  build_command: string;
  start_command: string;
  output_directory: string;
  app_port: number;
  health_check_path: string;
  migration_command: string;
  worker_command: string;
  scheduler_command: string;
  dockerfile_path: string;
  build_context: string;
  odoo_addons_paths: string[];
  odoo_filestore_path: string;
  odoo_update_policy: "changed_modules" | "manual" | "none";
  odoo_modules: string[];
}

export interface Domain {
  id: string;
  hostname: string;
  kind: "default_subdomain" | "custom";
  ssl_status: "pending" | "active" | "error";
  ssl_source: "auto" | "custom";
  custom_ssl_uploaded_at: string | null;
  ssl_expires_at?: string | null;
  dns_ok?: boolean;
  dns_checked_at?: string | null;
  dns_message?: string;
  created_at: string;
}

export type EnvironmentStatus = "provisioning" | "running" | "stopped" | "failed" | "deleting" | "sleeping" | "migrating";

export interface Environment {
  id: string;
  kind: "production" | "staging" | "development";
  branch: string;
  status: EnvironmentStatus;
  keep_awake?: boolean;
  allow_outgoing_mail?: boolean;
  // docs/dev/15-custom-domains.md: index 0 is always the default
  // subdomain (created at project-creation time); any others are
  // customer-added custom domains.
  domains: Domain[];
  // Which region this environment is placed in -- see
  // docs/dev/13-infrastructure-and-placement.md. Never the specific
  // server (name/provider/cost are operator-only, shown in the Ops Panel).
  region: string | null;
  latest_commit: {
    sha: string;
    message: string;
    author: string;
    url: string;
    status: DeploymentStatus;
    created_at: string;
  } | null;
  created_at: string;
}

export interface EnvironmentMetrics {
  cpu_percent: number;
  ram_used_mb: number;
  ram_limit_mb: number;
  disk_used_gb: number;
  disk_limit_gb: number;
  requests_per_minute: number;
  avg_response_ms: number;
  error_rate_percent: number;
  uptime_seconds: number;
  log_error_count_24h: number;
  log_warning_count_24h: number;
}

export interface MetricPoint {
  timestamp: string;
  cpu_percent: number;
  ram_used_mb: number;
  requests_per_minute: number;
  disk_read_kbps: number;
  disk_write_kbps: number;
}

export interface SlowRoute {
  path: string;
  avg_ms: number;
  call_count: number;
}

export type DateRange = "1h" | "24h" | "2d" | "7d" | "14d" | "30d";

export interface LogLine {
  timestamp: string;
  text: string;
  level: "info" | "warning" | "error";
}

export type DeploymentStatus =
  | "queued"
  | "building"
  | "testing"
  | "deploying"
  | "succeeded"
  | "failed"
  | "rolled_back"
  | "cancelled";

export interface Deployment {
  id: string;
  git_commit_sha: string;
  image_ref: string;
  status: DeploymentStatus;
  triggered_by: "push" | "manual" | "rollback" | "migration" | "commit" | "version";
  commit_message: string;
  commit_author: string;
  commit_url: string;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface Commit { sha: string; message: string; author: string; url: string; date: string }

export interface Backup {
  id: string;
  kind: "scheduled" | "pre_migration" | "manual" | "imported";
  size_bytes: number;
  verified_restored_at: string | null;
  created_at: string;
}

export interface DatabaseInspection {
  is_valid: boolean;
  error: string | null;
  detected_type: string;
  detected_type_label: string;
  database: string;
  has_filestore: boolean;
  filestore_file_count: number;
  size_bytes: number;
  sample_tables: string[];
  summary: string;
  is_odoo: boolean;
  is_django: boolean;
  compatible_with_project: boolean;
  compatibility_warning: string | null;
}

export interface InspectImportResponse {
  valid: boolean;
  import_token: string;
  inspection: DatabaseInspection;
  target_environment: {
    id: string;
    name: string;
    kind: "production" | "staging" | "development";
    requires_otp: boolean;
  };
}

export interface EnvironmentSecret {
  id: string;
  key: string;
  created_at: string;
}

export interface Invoice {
  id: string;
  number: string;
  project_name: string;
  amount_cents: number;
  status: "paid" | "failed";
  created_at: string;
}

export interface CustomInvoice {
  id: string;
  number: string;
  title: string;
  project_name: string;
  amount_cents: number;
  currency: string;
  status: "pending" | "paid" | "void";
  due_date: string | null;
  created_at: string;
  note: string;
}

export interface DeploymentRegion {
  code: string;
  label: string;
  provider: string;
  provider_region: string;
  monthly_adjustment_cents: number;
  available_capacity: {
    servers: number;
    free_ram_mb: number;
  };
}

export interface ProjectMember {
  id: string;
  email: string;
  name?: string;
  avatar?: string;
  role: "owner" | "manager" | "admin" | "developer" | "tester" | "billing_viewer" | "viewer";
  created_at: string;
  github_username?: string;
  github_state?: "" | "invited" | "added" | "failed";
  custom_role_id?: string | null;
  custom_role_name?: string;
}

export interface CustomRole {
  id: string;
  name: string;
  base_role: "admin" | "developer" | "tester" | "billing_viewer";
  production_access: boolean;
  description: string;
  members: number;
}

export interface ProjectInvitation {
  id: string;
  email: string;
  role: "manager" | "admin" | "developer" | "tester" | "billing_viewer" | "viewer";
  invited_by_email: string;
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
}

export interface Paginated<T> {
  next: string | null;
  previous: string | null;
  results: T[];
}

export interface SSHKey {
  id: string;
  label: string;
  public_key: string;
  fingerprint: string;
  created_at: string;
  last_used_at: string | null;
}

export interface ShellSessionSummary {
  user_email: string;
  ip: string;
  started_at: string;
  ended_at: string;
  duration_seconds: number;
}

export interface ShellConnectInfo {
  authorized: boolean;
  reason: string | null;
  ssh_username: string;
  gateway_host: string;
  gateway_port: number;
  has_ssh_key: boolean;
  recent_sessions: ShellSessionSummary[];
}

export interface ShellTicket {
  ticket: string;
  ws_url: string;
}

export type NotificationKind =
  | "backup_failed"
  | "deployment_failed"
  | "trial_ending"
  | "subscription_past_due"
  | "subscription_expired";

export type NotificationSeverity = "info" | "warning" | "critical";

export interface AppNotification {
  id: string;
  project_id: string;
  project_name: string;
  kind: NotificationKind;
  severity: NotificationSeverity;
  title: string;
  message: string;
  read_at: string | null;
  created_at: string;
}

export interface SupportAttachment {
  id: string;
  name: string;
  size: number;
  content_type: string;
}

export interface SupportMessage {
  id: string;
  is_staff_reply: boolean;
  body: string;
  created_at: string;
  attachments: SupportAttachment[];
}

export interface SupportTicket {
  id: string;
  subject: string;
  status: "open" | "answered" | "closed";
  priority: "low" | "normal" | "high" | "urgent";
  project: string | null;
  project_name: string | null;
  rating: number | null;
  rating_comment?: string;
  message_count: number;
  created_at: string;
  updated_at: string;
  messages?: SupportMessage[];
}

export interface UptimeSummary {
  uptime_percent: number | null;
  avg_response_ms: number | null;
  checks: number;
  last_check: { at: string; ok: boolean; status_code: number | null } | null;
  buckets: { at: string; ok: boolean; ms: number }[];
}

export interface AlertRule {
  id: string;
  metric: "down" | "cpu" | "memory" | "disk" | "response";
  threshold: number;
  enabled: boolean;
  firing: boolean;
  last_fired_at: string | null;
}

export interface ManualMethod {
  id: string;
  title: string;
  instructions: string;
}

export interface ManualPayment {
  id: string;
  project_name: string;
  method_title: string;
  months: number;
  amount_cents: number;
  reference: string;
  status: "pending" | "approved" | "rejected" | "cancelled";
  reviewer_note: string;
  created_at: string;
  reviewed_at: string | null;
}

export interface EnterpriseInfo {
  edition: "community" | "enterprise";
  repo: string;
  branch: string;
  has_token: boolean;
  platform_source: boolean;
  own_source_allowed: boolean;
}
