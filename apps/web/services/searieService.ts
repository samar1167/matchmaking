import { apiClient } from "@/services/api/client";
import type {
  CreateSearieConversationRequest,
  SearieConversation,
  SearieMessage,
} from "@/types/searie";

const conversationPath = (conversationId: number) =>
  `/searie/conversations/${conversationId}/`;

export const searieService = {
  async list(): Promise<SearieConversation[]> {
    const { data } = await apiClient.get<SearieConversation[] | { results?: SearieConversation[] }>(
      "/searie/conversations/",
    );
    return Array.isArray(data) ? data : data.results ?? [];
  },

  async get(conversationId: number): Promise<SearieConversation> {
    const { data } = await apiClient.get<SearieConversation>(conversationPath(conversationId));
    return data;
  },

  async create(payload: CreateSearieConversationRequest): Promise<SearieConversation> {
    const { data } = await apiClient.post<SearieConversation>("/searie/conversations/", payload);
    return data;
  },

  async sendMessage(conversationId: number, content: string): Promise<SearieMessage> {
    const { data } = await apiClient.post<SearieMessage>(
      `${conversationPath(conversationId)}messages/`,
      { content },
    );
    return data;
  },
};
