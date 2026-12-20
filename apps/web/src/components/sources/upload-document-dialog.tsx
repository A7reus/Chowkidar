"use client";

import { FileUp } from "lucide-react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import * as React from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useUploadDocument } from "@/lib/api/hooks";
import type { DocumentUploadResponse } from "@/lib/api/types";
import { useErrorMessage } from "@/lib/api/use-error-message";
import { formatNumber } from "@/lib/utils";

export const DOCUMENT_ACCEPT = ".pdf,.txt,.md,.markdown,.html,.htm";
export const DOCUMENT_MAX_MB = 10;

export function UploadDocumentDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  // The body mounts only while open, so each opening starts with fresh state.
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? <UploadDocumentBody onOpenChange={onOpenChange} /> : null}
    </Dialog>
  );
}

function UploadDocumentBody({
  onOpenChange,
}: {
  onOpenChange: (open: boolean) => void;
}) {
  const errorMessage = useErrorMessage();
  const t = useTranslations("imports");
  const common = useTranslations("common");
  const upload = useUploadDocument();
  const [file, setFile] = React.useState<File | null>(null);
  const [title, setTitle] = React.useState("");
  const [jurisdiction, setJurisdiction] = React.useState("GLOBAL");
  const [runPipeline, setRunPipeline] = React.useState(false);
  const [result, setResult] = React.useState<DocumentUploadResponse | null>(
    null,
  );

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!file) {
      toast.error(t("chooseFile"));
      return;
    }
    try {
      const response = await upload.mutateAsync({
        file,
        title: title.trim() || undefined,
        jurisdiction,
        runPipeline,
      });
      setResult(response);
      if (response.duplicate) toast.info(t("duplicate"));
      else toast.success(t("uploaded"), { description: response.message });
    } catch (error) {
      toast.error(t("uploadFailed"), {
        description: errorMessage(error),
      });
    }
  };

  return (
    <DialogContent className="max-w-lg">
      <DialogHeader>
        <div className="mb-1 flex size-9 items-center justify-center rounded-lg border border-accent/20 bg-accent/10 text-accent">
          <FileUp className="size-4" />
        </div>
        <DialogTitle>{t("uploadTitle")}</DialogTitle>
        <DialogDescription>{t("uploadSub")}</DialogDescription>
      </DialogHeader>

      {result ? (
        <div className="space-y-3" data-testid="upload-result">
          <p className="text-[12px] text-slate-200">
            {result.duplicate ? t("duplicate") : result.message}
          </p>
          <dl className="grid grid-cols-2 gap-2 text-[11px]">
            <div className="rounded-lg border border-border-soft p-2">
              <dt className="text-muted-2">{t("resultSignal")}</dt>
              <dd className="mt-0.5 truncate text-slate-200">{result.title}</dd>
            </div>
            <div className="rounded-lg border border-border-soft p-2">
              <dt className="text-muted-2">{t("resultChunks")}</dt>
              <dd className="mt-0.5 text-slate-200">{result.chunks}</dd>
            </div>
            <div className="rounded-lg border border-border-soft p-2">
              <dt className="text-muted-2">{t("resultPages")}</dt>
              <dd className="mt-0.5 text-slate-200">{result.pages ?? "—"}</dd>
            </div>
            <div className="rounded-lg border border-border-soft p-2">
              <dt className="text-muted-2">{t("resultChars")}</dt>
              <dd className="mt-0.5 text-slate-200">
                {formatNumber(result.chars)}
              </dd>
            </div>
          </dl>
          {result.truncated ? (
            <p className="text-[10px] text-amber-300">{t("resultTruncated")}</p>
          ) : null}
          {result.pipeline || result.pipeline_error ? (
            <p className="text-[10px] text-muted">
              {t("pipelineResult")}:{" "}
              {result.pipeline?.message ?? result.pipeline_error}
            </p>
          ) : null}
          <p className="break-all font-mono text-[9px] text-muted-2">
            sha256 {result.sha256}
          </p>
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
            >
              {t("close")}
            </Button>
            <Button asChild>
              <Link href={`/signals?signal=${result.signal_id}`}>
                {t("openSignal")}
              </Link>
            </Button>
          </DialogFooter>
        </div>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="upload-file">{t("file")}</Label>
            <Input
              id="upload-file"
              type="file"
              accept={DOCUMENT_ACCEPT}
              onChange={(event) => setFile(event.target.files?.[0] ?? null)}
            />
            <p className="text-[10px] text-muted-2">
              {t("fileHint", { size: DOCUMENT_MAX_MB })}
            </p>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="upload-title">{t("docTitle")}</Label>
            <Input
              id="upload-title"
              value={title}
              maxLength={300}
              onChange={(event) => setTitle(event.target.value)}
              placeholder={t("docTitlePlaceholder")}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="upload-jurisdiction">{t("jurisdiction")}</Label>
            <select
              id="upload-jurisdiction"
              value={jurisdiction}
              onChange={(event) => setJurisdiction(event.target.value)}
              className="h-9 w-full rounded-md border border-border bg-transparent px-2 text-[12px] text-slate-200"
            >
              {["GLOBAL", "BD", "EU", "US", "UK"].map((code) => (
                <option key={code} value={code} className="bg-slate-900">
                  {code}
                </option>
              ))}
            </select>
          </div>
          <label className="flex items-center gap-2 text-[11px] text-slate-300">
            <input
              type="checkbox"
              checked={runPipeline}
              onChange={(event) => setRunPipeline(event.target.checked)}
            />
            {t("runPipeline")}
          </label>
          <DialogFooter>
            <Button
              type="button"
              variant="ghost"
              onClick={() => onOpenChange(false)}
            >
              {common("cancel")}
            </Button>
            <Button type="submit" loading={upload.isPending} disabled={!file}>
              <FileUp />
              {t("upload")}
            </Button>
          </DialogFooter>
        </form>
      )}
    </DialogContent>
  );
}
