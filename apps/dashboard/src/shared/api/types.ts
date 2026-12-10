/** Named aliases for the generated backend schema (do not hand-write API shapes). */
import type { components } from "./schema";

type Schemas = components["schemas"];
export type MissionSummary = Schemas["MissionSummary"];
export type MissionView = Schemas["MissionView"];
export type RevisionView = Schemas["RevisionView"];
export type ExecutionView = Schemas["ExecutionView"];
export type UavStatusView = Schemas["UavStatusView"];
export type FleetView = Schemas["FleetView"];
export type RunView = Schemas["RunView"];
export type ReportView = Schemas["ReportView"];
export type ReportRejectionView = Schemas["ReportRejectionView"];
export type SightingView = Schemas["SightingView"];
export type AnnotationView = Schemas["AnnotationView"];
export type PictureView = Schemas["PictureView"];
export type AnalysisView = Schemas["AnalysisView"];
export type AgentStatus = Schemas["AgentStatus"];
export type ZoneView = Schemas["ZoneView"];
export type LoginResponse = Schemas["LoginResponse"];
export type MissionSpec = Schemas["MissionSpec"];
export type OperatingLimits = Schemas["OperatingLimits"];
export type ReadinessView = Schemas["ReadinessView"];
export type RejectionResult = Schemas["RejectionResult"];
export type CompiledRoute = Schemas["CompiledRoute"];
export type MissionEnvelope = Schemas["MissionEnvelope"];
export type SurveyRequest = Schemas["SurveyRequest"];
/** A resolved survey pattern as the operator reviews it; absent for the zone's lawnmower. */
export type SurveySelection = NonNullable<MissionEnvelope["survey"]>;
