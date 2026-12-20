"use client";

import { Download, Sheet } from "lucide-react";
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
import { downloadSupplierTemplate, useImportSuppliers } from "@/lib/api/hooks";
import type { SupplierImportReport } from "@/lib/api/types";
import { useErrorMessage } from "@/lib/api/use-error-message";
import { cn } from "@/lib/utils";

export const SUPPLIER_ACCEPT = ".csv,.xlsx";

const statusTone: Record<string, string> = {
  created: "text-emerald-300",
  updated: "text-sky-300",
  unchanged: "text-slate-400",
  rejected: "text-rose-300",
};

export function ImportSuppliersDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  // The body mounts only while open, so each opening starts with fresh state.
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? <ImportSuppliersBody onOpenChange={onOpenChange} /> : null}
    </Dialog>
  );
}

function ImportSuppliersBody({
  onOpenChange,
}: {
  onOpenChange: (open: boolean) => void;
}) {
  const errorMessage = useErrorMessage();
  const t = useTranslations("imports");
  const common = useTranslations("common");
  const importSuppliers = useImportSuppliers();
  const [file, setFile] = React.useState<File | null>(null);
  const [dryRun, setDryRun] = React.useState(true);
  const [report, setReport] = React.useState<SupplierImportReport | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!file) {
      toast.error(t("chooseFile"));
      return;
    }
    try {
      const result = await importSuppliers.mutateAsync({ file, dryRun });
      setReport(result);
      toast.success(result.dry_run ? t("dryRunDone") : t("importDone"));
    } catch (error) {
      toast.error(t("importFailed"), {
        description: errorMessage(error),
      });
    }
  };

  const template = async () => {
    try {
      await downloadSupplierTemplate();
    } catch (error) {
      toast.error(errorMessage(error));
    }
  };

  return (
    <DialogContent className="max-w-2xl">
      <DialogHeader>
        <div className="mb-1 flex size-9 items-center justify-center rounded-lg border border-accent/20 bg-accent/10 text-accent">
          <Sheet className="size-4" />
        </div>
        <DialogTitle>{t("importTitle")}</DialogTitle>
        <DialogDescription>{t("importSub")}</DialogDescription>
      </DialogHeader>

      <form onSubmit={submit} className="space-y-4">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-56 flex-1 space-y-1.5">
            <Label htmlFor="supplier-file">{t("file")}</Label>
            <Input
              id="supplier-file"
              type="file"
              accept={SUPPLIER_ACCEPT}
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setReport(null);
              }}
            />
          </div>
          <Button
            type="button"
            variant="secondary"
            onClick={() => void template()}
          >
            <Download />
            {t("downloadTemplate")}
          </Button>
        </div>
        <label className="flex items-center gap-2 text-[11px] text-slate-300">
          <input
            type="checkbox"
            checked={dryRun}
            onChange={(event) => setDryRun(event.target.checked)}
          />
          {t("dryRun")}
        </label>

        {report ? (
          <div className="space-y-2" data-testid="import-report">
            <div className="grid grid-cols-4 gap-2 text-center">
              {(["created", "updated", "unchanged", "rejected"] as const).map(
                (key) => (
                  <div
                    key={key}
                    className="rounded-lg border border-border-soft p-2"
                  >
                    <p className="text-[9px] uppercase tracking-wider text-muted-2">
                      {t(key)}
                    </p>
                    <p
                      className={cn(
                        "font-display text-lg font-semibold",
                        statusTone[key],
                      )}
                    >
                      {report[key]}
                    </p>
                  </div>
                ),
              )}
            </div>
            {report.dry_run ? (
              <p className="text-[10px] text-amber-300">{t("dryRunDone")}</p>
            ) : null}
            <div className="max-h-64 overflow-auto rounded-lg border border-border-soft">
              <table className="w-full text-left text-[10px]">
                <thead className="sticky top-0 bg-slate-900 text-muted-2">
                  <tr>
                    <th className="px-2 py-1.5">{t("row")}</th>
                    <th className="px-2 py-1.5">{t("name")}</th>
                    <th className="px-2 py-1.5">{t("status")}</th>
                    <th className="px-2 py-1.5">{t("detail")}</th>
                  </tr>
                </thead>
                <tbody>
                  {report.rows.map((row) => (
                    <tr key={row.row} className="border-t border-border-soft">
                      <td className="px-2 py-1 font-mono text-muted-2">
                        {row.row}
                      </td>
                      <td className="px-2 py-1 text-slate-200">
                        {row.name}
                        {row.country ? (
                          <span className="text-muted-2"> · {row.country}</span>
                        ) : null}
                      </td>
                      <td className={cn("px-2 py-1", statusTone[row.status])}>
                        {t(row.status)}
                      </td>
                      <td className="px-2 py-1 text-muted">
                        {row.reason ?? (row.changed_fields ?? []).join(", ")}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : null}

        <DialogFooter>
          <Button
            type="button"
            variant="ghost"
            onClick={() => onOpenChange(false)}
          >
            {report ? t("close") : common("cancel")}
          </Button>
          <Button
            type="submit"
            loading={importSuppliers.isPending}
            disabled={!file}
          >
            <Sheet />
            {dryRun ? t("runDryRun") : t("runImport")}
          </Button>
        </DialogFooter>
      </form>
    </DialogContent>
  );
}
