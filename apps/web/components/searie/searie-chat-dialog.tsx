"use client";

import { isAxiosError } from "axios";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { searieService } from "@/services/searieService";
import type {
  SearieConversation,
  SearieRelationshipContext,
} from "@/types/searie";
import { SearieReply } from "./searie-reply";

const contextOptions: Array<{ value: SearieRelationshipContext; label: string }> = [
  { value: "prospective", label: "Considering / prospective" },
  { value: "dating", label: "Dating" },
  { value: "committed", label: "Committed relationship" },
  { value: "married", label: "Married" },
  { value: "past", label: "Past relationship" },
];

const errorMessage = (error: unknown, fallback: string) => {
  if (!isAxiosError(error)) {
    return fallback;
  }
  const data = error.response?.data;
  if (data && typeof data === "object") {
    const detail = "detail" in data ? data.detail : "error" in data ? data.error : null;
    if (typeof detail === "string") {
      return detail;
    }
    const errors = Object.values(data).find(Array.isArray);
    if (typeof errors?.[0] === "string") {
      return errors[0];
    }
  }
  return fallback;
};

export function SearieChatDialog({
  compatibilityScoreId,
  open,
  personName,
  onClose,
}: {
  compatibilityScoreId: number | null;
  open: boolean;
  personName: string;
  onClose: () => void;
}) {
  const [conversation, setConversation] = useState<SearieConversation | null>(null);
  const [context, setContext] = useState<SearieRelationshipContext>("prospective");
  const [notes, setNotes] = useState("");
  const [draft, setDraft] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [isStarting, setIsStarting] = useState(false);
  const [isSending, setIsSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !compatibilityScoreId) {
      return;
    }

    let cancelled = false;
    setConversation(null);
    setError(null);
    setDraft("");
    setContext("prospective");
    setNotes("");
    setIsLoading(true);

    void searieService
      .list()
      .then(async (conversations) => {
        const existing = conversations.find(
          (item) => item.compatibility_score === compatibilityScoreId,
        );
        if (!existing || cancelled) {
          return;
        }
        const completeConversation = await searieService.get(existing.id);
        if (!cancelled) {
          setConversation(completeConversation);
        }
      })
      .catch((requestError) => {
        if (!cancelled) {
          setError(errorMessage(requestError, "Unable to load your SEARIE conversation."));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [compatibilityScoreId, open]);

  const startReading = async () => {
    if (!compatibilityScoreId) {
      return;
    }
    try {
      setIsStarting(true);
      setError(null);
      const created = await searieService.create({
        compatibility_score_id: compatibilityScoreId,
        relationship_context: context,
        relationship_notes: notes.trim(),
      });
      setConversation(created);
    } catch (requestError) {
      setError(errorMessage(requestError, "Unable to start your SEARIE reading."));
    } finally {
      setIsStarting(false);
    }
  };

  const sendMessage = async () => {
    const content = draft.trim();
    if (!conversation || !content) {
      return;
    }
    try {
      setIsSending(true);
      setError(null);
      const reply = await searieService.sendMessage(conversation.id, content);
      setConversation((current) => current && {
        ...current,
        messages: [
          ...current.messages,
          {
            id: -Date.now(),
            role: "user",
            content,
            created_at: new Date().toISOString(),
          },
          reply,
        ],
      });
      setDraft("");
    } catch (requestError) {
      setError(errorMessage(requestError, "Unable to send your message. Please try again."));
    } finally {
      setIsSending(false);
    }
  };

  if (!open || !compatibilityScoreId) {
    return null;
  }

  return (
    <div aria-modal="true" className="fixed inset-0 z-[60] grid place-items-center bg-[#2d1718]/60 px-4 py-6" role="dialog">
      <div className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-[#EABFB9] bg-[#fafafa] shadow-[0_24px_80px_rgba(45,23,24,0.32)]">
        <div className="flex items-start justify-between border-b border-[#EABFB9] px-6 py-5">
          <div>
            <p className="text-[11px] font-bold uppercase tracking-[0.22em] text-[#A22E34]">SEARIE</p>
            <h2 className="mt-1 font-display text-3xl font-bold text-[#2d1718]">Your reading with {personName}</h2>
          </div>
          <button aria-label="Close SEARIE" className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-[#C07771] text-xl font-bold text-[#901214]" type="button" onClick={onClose}>×</button>
        </div>

        {isLoading ? <p className="p-6 text-sm text-[#2d1718]/70">Loading your reading…</p> : null}
        {error ? <p className="mx-6 mt-5 rounded-lg border border-[#EABFB9] bg-[#fdf1f0] px-4 py-3 text-sm text-[#901214]">{error}</p> : null}

        {!isLoading && !conversation ? (
          <div className="space-y-5 p-6">
            <p className="text-sm leading-6 text-[#2d1718]/72">SEARIE will use this saved compatibility result to give you a tailored reading.</p>
            <label className="block text-sm font-semibold text-[#2d1718]">Where are you in this relationship?
              <select className="mt-2 w-full rounded-md border border-[#C07771] bg-white px-3 py-2 text-sm" value={context} onChange={(event) => setContext(event.target.value as SearieRelationshipContext)}>
                {contextOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
            </label>
            <label className="block text-sm font-semibold text-[#2d1718]">Anything SEARIE should know? <span className="font-normal text-[#2d1718]/55">Optional</span>
              <textarea className="mt-2 min-h-24 w-full rounded-md border border-[#C07771] bg-white px-3 py-2 text-sm" maxLength={2000} value={notes} onChange={(event) => setNotes(event.target.value)} />
            </label>
            <Button disabled={isStarting} onClick={() => void startReading()}>{isStarting ? "Preparing your reading…" : "Start SEARIE reading"}</Button>
          </div>
        ) : null}

        {conversation ? (
          <>
            <div className="flex-1 space-y-4 overflow-y-auto p-6">
              {conversation.messages.map((message) => (
                <div className={message.role === "assistant" ? "mr-8 rounded-2xl bg-[#fdf1f0] p-4 text-[#2d1718]" : "ml-8 rounded-2xl bg-[#901214] p-4 text-white"} key={message.id}>
                  <p className="mb-1 text-[10px] font-bold uppercase tracking-[0.18em] opacity-65">{message.role === "assistant" ? "SEARIE" : "You"}</p>
                  {message.role === "assistant" ? (
                    <SearieReply content={message.content} />
                  ) : (
                    <p className="whitespace-pre-wrap text-sm leading-6">{message.content}</p>
                  )}
                </div>
              ))}
            </div>
            <form className="border-t border-[#EABFB9] p-4" onSubmit={(event) => { event.preventDefault(); void sendMessage(); }}>
              <div className="flex gap-3">
                <input className="min-w-0 flex-1 rounded-full border border-[#C07771] bg-white px-4 py-3 text-sm" disabled={isSending} maxLength={4000} placeholder="Ask about this relationship…" value={draft} onChange={(event) => setDraft(event.target.value)} />
                <Button disabled={isSending || !draft.trim()} type="submit">{isSending ? "Sending…" : "Send"}</Button>
              </div>
            </form>
          </>
        ) : null}
      </div>
    </div>
  );
}
