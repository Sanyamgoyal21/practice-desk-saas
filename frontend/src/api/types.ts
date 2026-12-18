export type Role = "owner" | "admin" | "accountant" | "client_user";
export type DocStatus = "QUEUED" | "PROCESSING" | "READY" | "FAILED";
export interface User { id: string; email: string; full_name: string }
export interface FirmSummary { id: string; name: string; role: Role }
export interface Session { access_token: string; user: User; active_firm: FirmSummary | null; firms: FirmSummary[] }
export interface Member { user_id: string; email: string; full_name: string; role: Role; client_ids: string[] }
export interface Invitation { id: string; email: string; role: Role; client_ids: string[]; expires_at: string; accepted_at: string | null; invite_token?: string | null; invite_link?: string | null }
export interface Client { id: string; firm_id: string; name: string; description: string; gstin: string | null; index_version: number; created_at: string }
export interface ClientDetail extends Client { document_counts: Record<string, number>; members: Member[] }
export interface Doc {
  id: string; client_id: string; filename: string; mime_type: string; size_bytes: number; sha256: string; status: DocStatus;
  failed_stage: string | null; error_code: string | null; error_message: string | null; doc_type: string | null; page_count: number | null;
  ocr_pages: number; mean_ocr_confidence: number | null; warning_count: number; created_at: string; updated_at: string; ready_at: string | null;
}
export interface Job { id: string; stage: string; status: string; attempts: number; max_attempts: number; run_after: string; last_error: string | null; fault_injection: string | null; started_at: string | null; finished_at: string | null }
export interface DocStatusOut { document_id: string; status: DocStatus; failed_stage: string | null; error_code: string | null; error_message: string | null; job: Job | null; events: { stage: string; event: string; attempt: number; message: string | null; created_at: string }[] }
export interface UploadResult { filename: string; accepted: boolean; duplicate: boolean; document_id: string | null; job_id: string | null; status: string | null; error_code: string | null; error: string | null }
export type BBox = [number, number, number, number];
export interface Provenance { document_id: string; page: number | null; bbox: BBox | null; anchor_text: string | null; method: string; confidence: number | null }
export interface Field { name: string; group: string; value: string | null; numeric_value: number | null; source: Provenance }
export interface LineItem { row_index: number; sku: string | null; description: string | null; hsn: string | null; quantity: number | null; uom: string | null; unit_price: number | null; tax_rate: string | null; amount: number | null; raw_cells: Record<string, unknown>; source: Provenance }
export interface Party { role: string; name: string | null; gstin: string | null; source: Provenance }
export interface Warning { code: string; severity: "info" | "review" | "error"; message: string; page: number | null; bbox: BBox | null; anchor_text: string | null; confidence: number | null }
export interface Page { page: number; width: number; height: number; method: string; rotation_applied: number; ocr_confidence: number | null; text: string; layout: any; image_url: string | null }
export interface Extraction { document: Doc; pages: Page[]; fields: Field[]; line_items: LineItem[]; parties: Party[]; tables: any[]; warnings: Warning[]; reconciliation: any }
export interface Citation { id: string; rank: number; document_id: string; filename: string; page: number; bbox: BBox | null; quote: string; section_path: string; context_text: string; score: number | null; viewer_url: string }
export interface Message { id: string; role: "user" | "assistant"; content: string; meta: any; created_at: string; citations: Citation[] }
export interface Conversation { id: string; client_id: string; title: string; created_at: string; updated_at: string }
export interface ConversationDetail extends Conversation { messages: Message[] }
export interface Activity { id: number; action: string; user_id: string | null; client_id: string | null; target_type: string | null; target_id: string | null; detail: any; created_at: string; actor_name?: string | null; client_name?: string | null }
export interface FirmDoc extends Doc { client_name: string; job_stage: string | null; job_status: string | null; job_attempts: number | null }
export interface Trend { clients_7d: number; clients_prev_7d: number; ready_7d: number; ready_prev_7d: number; failed_7d: number; failed_prev_7d: number; uploads_7d: number; uploads_prev_7d: number }
export interface RecentUpload { id: string; filename: string; client_id: string; client_name: string; status: DocStatus; created_at: string }
export interface FirmStats { clients: number; documents: number; by_status: Record<DocStatus, number>; recent_uploads: RecentUpload[]; trend: Trend }
