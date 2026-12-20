"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Plus, Wrench } from "lucide-react";
import { useTranslations } from "next-intl";
import * as React from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { useCreateAction } from "@/lib/api/hooks";
import { useErrorMessage } from "@/lib/api/use-error-message";
import { useEnumLabel } from "@/lib/labels";

const schema = z.object({
  // Messages are translation keys in the `risks` namespace, resolved when displayed.
  title: z.string().trim().min(6, "validationTitle"),
  description: z.string().trim().min(12, "validationDescription"),
  owner_role: z.enum(["analyst", "admin", "approver"]),
  due_date: z.string().optional(),
  priority: z.enum(["low", "medium", "high", "critical"]),
});

type Values = z.infer<typeof schema>;

export function AddActionDialog({
  riskId,
  open,
  onOpenChange,
}: {
  riskId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const errorMessage = useErrorMessage();
  const t = useTranslations("risks");
  const common = useTranslations("common");
  const label = useEnumLabel();
  const createAction = useCreateAction(riskId);
  const {
    register,
    handleSubmit,
    control,
    reset,
    formState: { errors },
  } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: {
      title: "",
      description: "",
      owner_role: "analyst",
      due_date: "",
      priority: "medium",
    },
  });

  React.useEffect(() => {
    if (open) {
      reset({
        title: "",
        description: "",
        owner_role: "analyst",
        due_date: "",
        priority: "medium",
      });
    }
  }, [open, reset]);

  const onSubmit = handleSubmit(async (values) => {
    try {
      await createAction.mutateAsync({
        title: values.title,
        description: values.description,
        owner_role: values.owner_role,
        due_date: values.due_date || null,
        priority: values.priority,
      });
      toast.success(t("actionCreated"), {
        description: t("actionCreatedBody"),
      });
      onOpenChange(false);
      reset();
    } catch (error) {
      toast.error(t("actionCreateFailed"), {
        description: errorMessage(error),
      });
    }
  });

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <div className="mb-1 flex size-9 items-center justify-center rounded-lg border border-accent/20 bg-accent/10 text-accent">
            <Wrench className="size-4" />
          </div>
          <DialogTitle>{t("addActionTitle")}</DialogTitle>
          <DialogDescription>{t("addActionSub")}</DialogDescription>
        </DialogHeader>

        <form onSubmit={onSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="action-title">{t("actionTitle")}</Label>
            <Input
              id="action-title"
              {...register("title")}
              placeholder={t("actionTitlePlaceholder")}
            />
            {errors.title ? (
              <p className="text-[10px] text-rose-300">{t(errors.title.message ?? "validationTitle")}</p>
            ) : null}
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="action-description">{t("actionDescription")}</Label>
            <Textarea
              id="action-description"
              {...register("description")}
              placeholder={t("actionDescriptionPlaceholder")}
              className="min-h-24"
            />
            {errors.description ? (
              <p className="text-[10px] text-rose-300">
                {t(errors.description.message ?? "validationDescription")}
              </p>
            ) : null}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="space-y-1.5">
              <Label htmlFor="action-owner-role">{t("ownerRole")}</Label>
              <Controller
                control={control}
                name="owner_role"
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="action-owner-role">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {["analyst", "admin", "approver"].map((role) => (
                        <SelectItem key={role} value={role}>
                          {label("role", role)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="action-priority">{common("priority")}</Label>
              <Controller
                control={control}
                name="priority"
                render={({ field }) => (
                  <Select value={field.value} onValueChange={field.onChange}>
                    <SelectTrigger id="action-priority">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {["low", "medium", "high", "critical"].map((priority) => (
                        <SelectItem key={priority} value={priority}>
                          {label("priority", priority)}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                )}
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="due-date">{t("dueDate")}</Label>
            <Input id="due-date" type="date" {...register("due_date")} />
          </div>

          <DialogFooter>
            <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
              {common("cancel")}
            </Button>
            <Button type="submit" loading={createAction.isPending}>
              <Plus />
              {t("addAction")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
