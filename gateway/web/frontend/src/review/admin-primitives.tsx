import { NumberInput } from "@/components/vibra/number-input";
import { validUnitLabel } from "@/lib/catalog-presentation";
import { timeZoneOptions } from "@/lib/time-zone-options";
import type { ReactNode } from "react";
import { useContext, useState } from "react";
import { AdminChoicesContext } from "./admin-choices-context";
import { AdminSurfaceContext } from "./admin-surface-context";
import { ReviewValidationContext } from "./review-validation-context";
import { ChevronDownIcon } from "lucide-react";
import fieldsCatalog from "./admin-fields.catalog.ts";
import copy from "./admin-copy.catalog.ts";
import { Spinner } from "@/components/ui/spinner";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  CardFooter,
  CardAction,
} from "@/components/ui/card";
import {
  Field,
  FieldGroup,
  FieldLabel,
  FieldDescription,
  FieldError,
  FieldSet,
  FieldLegend,
} from "@/components/ui/field";
import { Separator } from "@/components/ui/separator";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  Select,
  SelectTrigger,
  SelectValue,
  SelectContent,
  SelectGroup,
  SelectItem,
} from "@/components/ui/select";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Collapsible,
  CollapsibleTrigger,
  CollapsibleContent,
} from "@/components/ui/collapsible";
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogDescription,
  AlertDialogFooter,
} from "@/components/ui/alert-dialog";
import {
  Item,
  ItemContent,
  ItemTitle,
  ItemDescription,
  ItemActions,
  ItemGroup,
  ItemMedia,
} from "@/components/ui/item";

type Spec = {
  label: string;
  type: string;
  value: string;
  checked: boolean;
  required: boolean;
  options: { value: string; label: string }[];
  min?: string;
  max?: string;
  step?: string;
  maxlength?: string;
  placeholder?: string;
};
export type Values = Record<string, string | boolean>;
export type Confirmation = {
  title: string;
  detail: string;
  confirm?: string;
  danger?: boolean;
  protected?: boolean;
  execute?: () => void;
};
const fields = fieldsCatalog.fields as Record<string, Spec>;
export function AdminField({
  name, label, idPrefix = "admin-",
  values,
  set,
  readonly = false,
  disabled = false,
  options,
  description,
}: {
  name: string;
  label?: string;
  idPrefix?: string;
  values: Values;
  set: (key: string, value: string | boolean) => void;
  readonly?: boolean;
  disabled?: boolean;
  options?: { value: string; label: string }[];
  description?: string;
}) {
  disabled = disabled || name === 'f-relayqueue' && !values['f-nbrelay'] || name === 'r-seckey' && !values['r-sec'];
  const errors = useContext(ReviewValidationContext);
  const liveChoices = useContext(AdminChoicesContext);
  const field = fields[name];
  if (!field) return null;
  const id = idPrefix + name;
  const choices =
    options ?? liveChoices[name] ??
    (name === "tz-select"
      ? [
          { value: "auto", label: copy.timezone.automatic },
          ...timeZoneOptions(),
        ]
      : field.options);
  const value = String(values[name] ?? field.value);
  const error = errors[name] || (name === "operation-unit" && !validUnitLabel(value) ? copy.node.unitInvalid : undefined);
  const emptyOption = "__review_all__";
  const selectChoices = choices.map((choice) => ({
    ...choice,
    value: choice.value || emptyOption,
  }));
  const help =
    description ?? (field.type === "password" ? copy.savedSecret : undefined);
  if (field.type === "checkbox")
    return (
      <Field orientation="horizontal" className={["f-sec", "f-mtls"].includes(name) ? "min-h-8" : undefined} data-disabled={readonly || disabled || undefined}>
        <Checkbox
          id={id}
          checked={Boolean(values[name] ?? field.checked)}
          onCheckedChange={(checked) => set(name, checked)}
          disabled={readonly || disabled}
        />
        <FieldLabel htmlFor={id}>{label ?? field.label}</FieldLabel>
      </Field>
    );
  return (
    <Field
      data-disabled={readonly || disabled || undefined}
      data-invalid={!!error || undefined}
    >
      <FieldLabel htmlFor={id}>
        {label ?? field.label}
        {field.required ? " *" : ""}
      </FieldLabel>
      {field.type === "select" ? (
        <Select
          value={selectChoices.some(choice => choice.value === (value || emptyOption)) ? value || emptyOption : null}
          onValueChange={(v) => {
            if (v !== null) set(name, v === emptyOption ? "" : String(v));
          }}
          items={selectChoices}
          disabled={readonly || disabled}
        >
          <SelectTrigger
            id={id}
            wrapValue={name === "tz-select" || name === "quar-reason"}
            className="w-full"
            aria-describedby={help ? `${id}-help` : undefined}
            aria-invalid={!!error || undefined}
            aria-errormessage={error ? `${id}-error` : undefined}
          >
            <SelectValue placeholder={label ?? field.label} />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {selectChoices.map((o) => (
                <SelectItem key={o.value} value={o.value}>
                  {o.label}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
      ) : field.type === "textarea" ? (
        <Textarea
          id={id}
          value={value}
          onChange={(e) => set(name, e.target.value)}
          readOnly={readonly}
          disabled={disabled}
          aria-describedby={help ? `${id}-help` : undefined}
          aria-invalid={!!error || undefined}
          aria-errormessage={error ? `${id}-error` : undefined}
        />
      ) : field.type === "number" ? (
        <NumberInput
          id={id}
          value={value}
          onValueChange={(v) => set(name, v)}
          readOnly={readonly}
          disabled={disabled}
          min={field.min ? Number(field.min) : undefined}
          max={field.max ? Number(field.max) : undefined}
          step={field.step && field.step !== "any" ? Number(field.step) : undefined}
          required={field.required}
          placeholder={field.placeholder}
          autoComplete="off"
          aria-describedby={help ? `${id}-help` : undefined}
          aria-invalid={!!error || undefined}
          aria-errormessage={error ? `${id}-error` : undefined}
        />
      ) : (
        <Input
          id={id}
          type={
            field.type === "password"
              ? "password"
              : field.type === "number"
                ? "number"
                : field.type === "search"
                  ? "search"
                  : field.type === "url"
                    ? "url"
                  : "text"
          }
          value={value}
          onChange={(e) => set(name, e.target.value)}
          readOnly={readonly}
          disabled={disabled}
          min={field.min}
          max={field.max}
          step={field.step ?? "1"}
          maxLength={field.maxlength ? Number(field.maxlength) : undefined}
          required={field.required}
          placeholder={field.placeholder}
          autoComplete={field.type === "password" ? "new-password" : "off"}
          aria-describedby={help ? `${id}-help` : undefined}
          aria-invalid={!!error || undefined}
          aria-errormessage={error ? `${id}-error` : undefined}
        />
      )}
      {help && <FieldDescription id={`${id}-help`}>{help}</FieldDescription>}
      {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
    </Field>
  );
}
export function AdminFields({
  names,
  idPrefix,
  values,
  set,
  readonly = [],
  disabled = [],
}: {
  names: readonly string[];
  idPrefix?: string;
  values: Values;
  set: (key: string, value: string | boolean) => void;
  readonly?: readonly string[];
  disabled?: readonly string[];
}) {
  return (
    <FieldGroup className="grid grid-cols-1 items-start gap-5 sm:grid-cols-2">
      {names.map((name) => (
        <AdminField
          key={name}
          name={name}
          idPrefix={idPrefix}
          values={values}
          set={set}
          readonly={readonly.includes(name)}
          disabled={disabled.includes(name)}
        />
      ))}
    </FieldGroup>
  );
}
export function AdminSection({
  title,
  description,
  compactDescription = false,
  children,
  actions,
  headerActions,
}: {
  title: string;
  description?: string;
  compactDescription?: boolean;
  children: ReactNode;
  actions?: ReactNode;
  headerActions?: ReactNode;
}) {
  const sharedSurface = useContext(AdminSurfaceContext);
  if (sharedSurface) return (
    <FieldSet className="review-section min-w-0 gap-4">
      {title && <FieldLegend variant="label" className={headerActions ? "flex w-full flex-wrap items-center justify-between gap-2" : undefined}>{title}{headerActions}</FieldLegend>}
      {description && <FieldDescription className={compactDescription ? "text-xs" : undefined}>{description}</FieldDescription>}
      <FieldGroup className="gap-5">{children}</FieldGroup>
      {actions && <><Separator /><div className="flex flex-wrap justify-end gap-2">{actions}</div></>}
    </FieldSet>
  );
  return (
    <Card className="review-section">
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {headerActions && <CardAction>{headerActions}</CardAction>}
        {description && <CardDescription className={compactDescription ? "text-xs" : undefined}>{description}</CardDescription>}
      </CardHeader>
      <CardContent className="flex min-w-0 flex-col gap-5">
        {children}
      </CardContent>
      {actions && (
        <CardFooter className="flex flex-wrap justify-end gap-2">
          {actions}
        </CardFooter>
      )}
    </Card>
  );
}
export function AdminAdvanced({
  title = copy.advanced,
  children,
}: {
  title?: string;
  children: ReactNode;
}) {
  return (
    <Collapsible>
      <CollapsibleTrigger render={<Button variant="ghost" className="group" />}>
        <ChevronDownIcon data-icon="inline-start" className="group-data-[panel-open]:rotate-180 motion-safe:transition-transform" />
        {title}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="pt-4">{children}</div>
      </CollapsibleContent>
    </Collapsible>
  );
}
export function AdminFacts({ rows, annotations = {}, valueAnnotations = {} }: { rows: [string, ReactNode][]; annotations?: Record<string, ReactNode>; valueAnnotations?: Record<string, ReactNode> }) {
  return (
    <ItemGroup className="review-facts">
      {rows.map(([label, value]) => (
        <Item key={label} size="sm" role="listitem">
          <ItemContent>
            <ItemDescription className="flex items-center gap-1">{label}{annotations[label]}</ItemDescription>
            <span className="flex flex-wrap items-center gap-2 break-words text-sm tabular-nums">{value}{valueAnnotations[label]}</span>
          </ItemContent>
        </Item>
      ))}
    </ItemGroup>
  );
}
import { Progress, ProgressValue } from '@/components/ui/progress'
import type { UsbFlashProgress } from '@/lib/usb-flash-progress'
import firmwareCopy from './firmware-copy.catalog.ts'

export function AdminConfirmation({
  confirmation,
  finalFocus,
  close,
  operationBusy = false,
  operationText = "",
  firmwareProgress,
  operationProgress,
}: {
  confirmation: Confirmation | null;
  finalFocus?: () => HTMLElement | null;
  close: () => void;
  operationBusy?: boolean;
  operationText?: string;
  firmwareProgress?: UsbFlashProgress | null;
  operationProgress?: { description: string; value: number | null } | null;
}) {
  const [executedConfirmation, setExecutedConfirmation] = useState<Confirmation | null>(null);
  const [height, setHeight] = useState<number | undefined>();
  const protectedOperation = !!confirmation?.protected && executedConfirmation === confirmation;
  const locked = protectedOperation && operationBusy;
  const progress = protectedOperation ? firmwareProgress : null;
  const communicationProgress = protectedOperation ? operationProgress : null;
  const progressTitle = progress ? ({
    preparing: firmwareCopy.preparing,
    writing: firmwareCopy.installing,
    verifying: firmwareCopy.verifying,
    restoring: firmwareCopy.restoring,
    completed: firmwareCopy.completed,
    failed: firmwareCopy.failed,
    boot_unconfirmed: firmwareCopy.usbBootUnconfirmed,
    blocked: firmwareCopy.attemptBlocked,
  })[progress.phase] : null;
  const activeProgress = progress && !["completed", "failed", "boot_unconfirmed", "blocked"].includes(progress.phase);
  const header = (
    <AlertDialogHeader className={activeProgress ? "w-full" : undefined} aria-live={protectedOperation ? "polite" : undefined}>
      <div className="flex items-center justify-between gap-3">
        <AlertDialogTitle>{progressTitle ?? confirmation?.title}</AlertDialogTitle>
        {activeProgress && progress.phase === "writing" && progress.percent != null && <ProgressValue className="shrink-0" />}
      </div>
      {(!progress || progress.error) && <AlertDialogDescription>{progress ? progress.error : protectedOperation ? communicationProgress?.description || operationText || copy.statuses.scenarios.loading : confirmation?.detail}</AlertDialogDescription>}
    </AlertDialogHeader>
  );
  return (
    <AlertDialog
      open={confirmation !== null}
      onOpenChange={(open, details) => {
        if (!open && locked) { details.cancel(); return; }
        if (!open) close();
      }}
    >
      <AlertDialogContent finalFocus={finalFocus} className="max-h-[calc(100dvh-2rem)] overflow-y-auto" style={protectedOperation && !progress ? { minHeight: height } : undefined}>
        {activeProgress ? <Progress aria-label={progressTitle ?? undefined} value={progress.phase === "writing" ? progress.percent ?? null : null}>{header}</Progress> : header}
        {communicationProgress && !progress && <Progress value={communicationProgress.value} aria-label={communicationProgress.description} />}
        {(!progress || !locked) && <AlertDialogFooter>
          {protectedOperation ? <Button disabled={locked} onClick={close}>{locked && !progress && <Spinner data-icon="inline-start" aria-label={copy.statuses.scenarios.loading} />}{locked ? progressTitle ?? confirmation?.confirm ?? copy.actions.confirm : copy.actions.close}</Button> : <>
          <Button variant="outline" onClick={close}>{copy.actions.cancel}</Button>
          <Button variant={confirmation?.danger ? "destructive" : "default"} onClick={event => {
            if (confirmation?.protected) { setHeight((event.currentTarget.closest('[data-slot="alert-dialog-content"]') as HTMLElement | null)?.offsetHeight); setExecutedConfirmation(confirmation); }
            confirmation?.execute?.();
            if (!confirmation?.protected) close();
          }}>{confirmation?.confirm ?? copy.actions.confirm}</Button>
          </>}
        </AlertDialogFooter>}
      </AlertDialogContent>
    </AlertDialog>
  );
}
export function AdminOperation({
  title,
  description,
  onAction,
  action = title,
  actionLabel,
  icon,
}: {
  title: string;
  description: string;
  onAction: () => void;
  action?: string;
  actionLabel?: string;
  icon?: ReactNode;
}) {
  return (
    <Item role="listitem" className="review-operation items-start gap-3 px-0 py-4">
      <ItemContent><div className="flex min-w-0 items-start gap-3">
        {icon && <ItemMedia variant="icon">{icon}</ItemMedia>}
        <div className="flex min-w-0 flex-1 flex-col gap-1"><ItemTitle className="line-clamp-none">{title}</ItemTitle>
        <ItemDescription className="line-clamp-none">{description}</ItemDescription></div>
      </div></ItemContent>
      <ItemActions>
        <Button variant="outline" size="sm" aria-label={actionLabel} onClick={onAction}>
          {action}
        </Button>
      </ItemActions>
    </Item>
  );
}
