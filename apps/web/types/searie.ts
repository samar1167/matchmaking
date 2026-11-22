export type SearieRelationshipContext =
  | "dating"
  | "committed"
  | "married"
  | "past"
  | "prospective";

export interface SearieMessage {
  id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export interface SearieConversation {
  id: number;
  compatibility_score: number;
  relationship_context: SearieRelationshipContext;
  relationship_notes: string;
  messages: SearieMessage[];
  created_at: string;
  updated_at: string;
}

export interface CreateSearieConversationRequest {
  compatibility_score_id: number;
  relationship_context: SearieRelationshipContext;
  relationship_notes?: string;
}
