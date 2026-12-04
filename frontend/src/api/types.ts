// Types mirror backend/lazarus/models/*.py and engine/*.py. Fields marked
// optional are NEW or may be absent depending on backend version / mode.

export type PipelineStage =
  | "QUEUED" | "AUTOPSY" | "EXTRACTING_DNA" | "RECONSTRUCTING_SPECS"
  | "SYNTHESIZING" | "VERIFYING" | "REPAIRING"
  | "VERIFIED" | "PARTIALLY_VERIFIED" | "FAILED";

export type EventType = "STAGE_START" | "PROGRESS" | "STAGE_COMPLETE" | "STAGE_FAILED" | "HEARTBEAT";
export type Confidence = "HIGH" | "MEDIUM" | "LOW";
export type Severity = "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "INFO";
export type VerificationStatus = "PENDING" | "VERIFIED" | "DIVERGENT" | "INCONCLUSIVE";
export type Classification =
  | "UNEXPECTED_DIVERGENCE" | "INTENTIONAL_SECURITY_IMPROVEMENT"
  | "APPROVED_MODERNIZATION" | "INCONCLUSIVE";
export type ExecutionModeApi = "live" | "deterministic" | "replay";
export type ExecutionModeLabel = "LIVE" | "DETERMINISTIC" | "REPLAY";

export const TERMINAL_STAGES: PipelineStage[] = ["VERIFIED", "PARTIALLY_VERIFIED", "FAILED"];

export interface StructuredError { code: string; message: string; detail?: string | null }

export interface ProgressDetail { completed: number; total?: number | null; unit: string }

export interface PipelineEvent {
  job_id: string;
  timestamp: string;
  stage: PipelineStage;
  event_type: EventType;
  message: string;
  progress?: ProgressDetail | null;
  error?: StructuredError | null;
}

export interface StageRecord {
  stage: string;
  status: "completed" | "skipped" | "failed";
  completed_at?: string | null;
  note?: string | null;
}

export interface Job {
  job_id: string;
  stage: PipelineStage;
  execution_mode: string;
  source_type: string;
  sample_id?: string | null;
  created_at: string;
  updated_at: string;
  error?: Record<string, unknown> | null;
  stages?: StageRecord[];
  replay_of?: string | null;
  is_controlled_demonstration?: boolean;
  notes?: string[];
}

export interface JobCreated { job_id: string; status: string }

export interface SampleInfo {
  sample_id: string;
  name: string;
  description: string;
  language: string;
  features: string[];
  is_controlled_demonstration: boolean;
}

export interface ModeAvailability { mode: ExecutionModeLabel; available: boolean; reason: string }
export interface AppConfig {
  demo_mode: "live" | "restricted";
  ai_configured: boolean;
  ai_provider: string | null;
  execution_modes: ModeAvailability[];
  restrictions: string[];
}

export interface JobRequest {
  source_type: "sample" | "paste";
  sample_id?: string;
  source_text?: string;
  execution_mode: ExecutionModeApi;
}

// ---- source ----
export interface SourceFileMeta { path: string; language: string | null; size_bytes: number }
export interface SourceList { job_id: string; file_count: number; files: SourceFileMeta[] }
export interface SourceFile extends SourceFileMeta { job_id: string; content: string }

// ---- autopsy ----
export interface VulnerabilityFinding {
  finding_id: string;
  severity: Severity;
  confidence: Confidence;
  category: string;
  description: string;
  file_path: string;
  line_start: number;
  line_end: number;
  evidence_snippet: string;
  remediation: string;
  variables_involved: string[];
}
export interface ColumnDefinition { name: string; type: string; nullable: boolean; primary_key: boolean }
export interface DatabaseSchemaItem {
  table_name: string;
  columns: ColumnDefinition[];
  detected_constraints: string[];
  source_file: string;
  line_start: number;
}
export interface AutopsyReport {
  job_id: string;
  completed_at: string;
  source_hash: string;
  detected_languages: { language: string; version: string; confidence: Confidence }[];
  dependencies: { name: string; version?: string | null; source: string }[];
  schema_items: DatabaseSchemaItem[];
  entry_points: { file_path: string; line: number; pattern: string }[];
  vulnerability_findings: VulnerabilityFinding[];
  unsupported_constructs: { file_path: string; line: number; construct: string; description: string }[];
  analysis_limitations: string[];
  supported_execution: boolean;
}

// ---- DNA ----
export interface SourceEvidence { file_path: string; line_start: number; line_end: number; snippet: string }
export interface BusinessRule {
  rule_id: string;
  name: string;
  description: string;
  category: string;
  inputs: string[];
  outputs: string[];
  preconditions: string[];
  postconditions: string[];
  invariants: string[];
  error_behavior: string[];
  source_evidence: SourceEvidence[];
  confidence: Confidence;
  verification_status: VerificationStatus;
  unresolved_ambiguities: string[];
  inference_basis: "code_behavior" | "source_documentation" | "both";
}
export interface SoftwareDNA {
  job_id: string;
  completed_at: string;
  source_hash: string;
  business_rules: BusinessRule[];
  database_entities: { entity_id: string; table_name: string; columns: ColumnDefinition[]; invariants: string[] }[];
  state_transitions: { from_state: string; to_state: string; trigger: string; conditions: string[] }[];
  business_invariants: string[];
  extraction_model: string;
  extraction_confidence: Confidence;
}

// ---- specs ----
export interface TraceabilityLink {
  rule_id: string;
  requirement_ids: string[];
  implementation_paths: string[];
  verification_test_ids: string[];
}
export interface TraceabilityMap {
  job_id: string;
  links: Record<string, TraceabilityLink>;
  generated_at: string;
}
export interface SpecArtifacts {
  job_id: string;
  completed_at: string;
  requirements_md: string;
  design_md: string;
  tasks_md: string;
  traceability_map: TraceabilityMap;
  generation_model: string;
}

// ---- modern variants (NEW) ----
export interface ModernVariant {
  id: "generated" | "target" | "repaired";
  label: string;
  description: string;
  files: string[];
}
export interface ModernList { variants: ModernVariant[] }
export interface ModernFile { path: string; content: string }

// ---- verification ----
export interface ExecutionResult {
  exit_code?: number | null;
  return_value?: unknown;
  db_mutations?: unknown[];
  exception_type?: string | null;
  exception_message?: string | null;
  duration_ms?: number;
  timed_out?: boolean;
  db_state?: Record<string, unknown> | null;
}
export interface TestCaseRecord {
  test_id: string;
  operation: string;
  input_data: Record<string, unknown>;
  legacy_result: ExecutionResult;
  modern_result: ExecutionResult;
  classification: Classification | null;
  associated_rule_id?: string | null;
  regression_file?: string | null;
  reason?: string | null;
}
export interface VerificationReport {
  job_id: string;
  completed_at: string;
  mode: "quick" | "deep";
  random_seed: number;
  total_examples: number;
  agreed: number;
  unexpected_divergences: number;
  intentional_improvements: number;
  approved_modernizations: number;
  inconclusive: number;
  test_cases: TestCaseRecord[];
  operations_tested: string[];
  operations_untested: string[];
  baseline_hash: string;
  runtime_seconds: number;
  budget_exhausted: boolean;
  total_steps?: number;
  input_categories?: Record<string, number>;
  examples_per_operation?: Record<string, number>;
  modern_target?: string;
  scope_notes?: string[];
  environment?: Record<string, string>;
}
export interface InvariantSummary {
  invariant_id: string;
  description: string;
  cases_checked: number;
  legacy_violations: string[];
  modern_violations: string[];
  legacy_violation_count: number;
  modern_violation_count: number;
}
export interface VerificationView {
  target_id: string;
  label: string;
  is_controlled_demonstration: boolean;
  final_state: "VERIFIED" | "PARTIALLY_VERIFIED";
  state_reasons: string[];
  initial_report: VerificationReport;
  final_report: VerificationReport;
  invariants: InvariantSummary[];
  artifact_hashes: Record<string, string>;
}

// ---- counterexamples ----
export interface Step { op: string; args: Record<string, unknown> }
export interface Case { case_id: string; category: string; description?: string; steps: Step[] }
export interface StepResult {
  return_value?: unknown;
  /** Python repr of return_value from the API: keeps 0 and 0.0 apart, which JSON parsing does not. */
  return_value_repr?: string;
  exception_type?: string | null;
  exception_message?: string | null;
  timed_out?: boolean;
  db_state?: Record<string, unknown[]> | null;
}
export interface StepDiff { step_index: number; op: string; fields: string[]; approved_change_id?: string | null }
export interface DivergenceRecord {
  target_op: string;
  original_case: Case;
  minimized_case: Case;
  legacy_step: StepResult;
  modern_step: StepResult;
  legacy_result: { case_id: string; steps: StepResult[]; initial_db_state?: unknown; duration_ms?: number };
  verdict: {
    case_id: string;
    classification: Classification | null;
    diffs: StepDiff[];
    approved_change_ids: string[];
    reason: string;
  };
  associated_rule_id?: string | null;
  regression_file: string;
  occurrences: number;
  minimization_rounds: number;
}

// ---- repairs ----
export interface RepairAttempt {
  attempt_number: number;
  target_test_id: string;
  associated_rule_id?: string | null;
  patch_diff: string;
  patch_applied: boolean;
  target_test_passed: boolean;
  regressions_introduced: string[];
  rejected: boolean;
  rejection_reason?: string | null;
}
export type RepairsResponse =
  | { performed: false; reason: string }
  | {
      performed: true;
      proposer?: string | null;
      attempts: RepairAttempt[];
      resolved_divergences: string[];
      unresolved_divergences: string[];
      max_attempts: number;
      repair_model?: string;
      baseline_integrity_verified?: boolean;
      protocol_violations?: string[];
      final_evaluation_examples?: number;
      final_evaluation_divergences?: number;
      final_evaluation_inconclusive?: number;
      is_controlled_demonstration?: boolean;
    };

// ---- report ----
export interface SynthesisChange {
  change_type: string;
  rule_id?: string | null;
  description: string;
  legacy_pattern: string;
  modern_pattern: string;
  rationale: string;
}
export interface VerificationSummary {
  total_examples: number;
  agreed: number;
  agreement_description: string;
  unexpected_divergences: number;
  is_complete_equivalence_claimed: boolean;
  operations_tested: string[];
  operations_untested: string[];
}
export interface AppCheck { name: string; ok: boolean; detail: string }

export interface ResurrectionReport {
  application_checks?: AppCheck[];
  application_checks_target?: string | null;
  application_checks_as_synthesized?: AppCheck[];
  job_id: string;
  generated_at: string;
  source_hash: string;
  artifact_hashes: Record<string, string>;
  execution_mode: string;
  is_controlled_demonstration: boolean;
  business_rules: BusinessRule[];
  security_findings: VulnerabilityFinding[];
  security_remediations: SynthesisChange[];
  verification_summary: VerificationSummary;
  repair_history: RepairAttempt[];
  unresolved_divergences: Record<string, unknown>[];
  database_compatibility_notes: string[];
  known_limitations: string[];
  traceability_map: TraceabilityMap;
  // possible extensions (backend is extending this model)
  final_state?: string;
  state_reasons?: string[];
  stages?: StageRecord[];
  notes?: string[];
  [key: string]: unknown;
}
