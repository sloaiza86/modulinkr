"use client";
// Title: Time Picker
// Description: Shadcn time picker with scrollable hour, minute, second and AM/PM columns, a typable input, steps, bounds and localized labels.
import { useContext, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, } from "react";
import { cn } from "cn";
import { flushSync } from "react-dom";
import { Button } from "@/components/ui/button.tsx";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput, } from "@/components/ui/input-group.tsx";
import { Popover, PopoverContent, PopoverTrigger, } from "@/interface/controls/components/ui/popover.jsx";
import { ClockIcon } from "lucide-react";
import { mergeTimePickerI18n, pad, toSeconds, periodOf, sameTime, parseTimeValue, formatTimeValue, normalizeTyped, parseTimeInput, stepValues, gridSize, spanInWindow, hasEnabled, nearestEnabled, walkEnabled, stepEnabled, firstEnabledTime, TimePickerContext, SurfaceContext, useTimePickerContext, pickNow, } from "@/components/reui/time-picker-model.ts";
function assignRef(ref, node) {
    if (typeof ref === "function")
        ref(node);
    else if (ref)
        ref.current = node;
}
export function TimePicker({ value, defaultValue = null, onValueChange, open: openProp, defaultOpen = false, onOpenChange, hourCycle = 24, granularity = "minute", periodPosition = "end", hourStep, minuteStep, secondStep, min, max, isTimeDisabled, requireConfirm = false, fade = true, disabled = false, readOnly = false, invalid = false, name, form, required = false, inputRef, id: idProp, "aria-label": label, "aria-labelledby": labelledBy, "aria-describedby": describedBy, i18n: i18nProp, placeholder, className, children, }) {
    const generatedId = useId();
    const id = idProp ?? generatedId;
    const [uncontrolled, setUncontrolled] = useState(defaultValue);
    /* What a form reset restores, as a native field returns to its default. */
    const [initialValue] = useState(defaultValue);
    const [openState, setOpenState] = useState(defaultOpen);
    const [draft, setDraft] = useState(null);
    const open = openProp ?? openState;
    /* Every open and close drops the draft, a parent's included. */
    const [seenOpen, setSeenOpen] = useState(open);
    if (seenOpen !== open) {
        setSeenOpen(open);
        setDraft(null);
    }
    const goal = useRef(null);
    const focusTarget = useRef(null);
    const columns = useRef(null);
    const fieldRef = useRef(null);
    const resetRef = useRef(() => { });
    const raw = (value !== undefined ? value : uncontrolled) || null;
    const time = parseTimeValue(raw);
    const i18n = useMemo(() => mergeTimePickerI18n(i18nProp), [i18nProp]);
    const grid = useMemo(() => ({
        hours: stepValues(hourStep, 24),
        minutes: granularity === "hour" ? [0] : stepValues(minuteStep, 60),
        seconds: granularity === "second" ? stepValues(secondStep, 60) : [0],
        min: parseSeconds(min),
        max: parseSeconds(max),
        granularity,
        isTimeDisabled,
    }), [hourStep, minuteStep, secondStep, granularity, min, max, isTimeDisabled]);
    const firstEnabled = useMemo(() => firstEnabledTime(grid), [grid]);
    const setOpen = (next) => {
        if (next && disabled)
            return;
        if (openProp === undefined)
            setOpenState(next);
        onOpenChange?.(next);
    };
    const commit = (next) => {
        setDraft(null);
        const nextValue = next ? formatTimeValue(next, granularity) : null;
        if (nextValue === raw)
            return;
        if (value === undefined)
            setUncontrolled(nextValue);
        onValueChange?.(nextValue);
    };
    const context = {
        id,
        time,
        display: draft ? draft.time : time,
        grid,
        firstEnabled,
        hourCycle,
        granularity,
        periodPosition,
        i18n,
        disabled,
        readOnly,
        invalid,
        requireConfirm,
        required,
        fade,
        label,
        labelledBy,
        describedBy,
        open,
        setOpen,
        select: (next) => {
            if (disabled || readOnly)
                return;
            if (requireConfirm)
                setDraft({ time: next });
            else
                commit(next);
        },
        commit,
        confirm: () => {
            if (draft)
                commit(draft.time);
            if (open)
                setOpen(false);
        },
        hasDraft: draft !== null,
        discardDraft: () => setDraft(null),
        format: (next) => i18n.functions.formatValue(next, {
            hourCycle,
            granularity,
            periodPosition,
            labels: i18n.labels,
            formatSegment: i18n.functions.formatSegment,
        }),
        getGoal: () => goal.current,
        setGoal: (next) => {
            goal.current = next;
        },
        registerFocusTarget: (node) => {
            if (node)
                focusTarget.current = node;
        },
        registerColumns: (node) => {
            columns.current = node;
        },
        getColumns: () => columns.current,
    };
    useEffect(() => {
        resetRef.current = () => commit(parseTimeValue(initialValue));
    });
    /* Listens on the field's own root and asks for its form at reset time, so a
       `form` attribute is honoured. The restore waits a task, like a native
       reset's default action, because any listener may still cancel it. */
    const hasField = !!name || required;
    useEffect(() => {
        const root = fieldRef.current?.getRootNode();
        if (!root)
            return;
        let pending = 0;
        const onReset = (event) => {
            if (event.target !== fieldRef.current?.form)
                return;
            pending = window.setTimeout(() => {
                if (!event.defaultPrevented)
                    resetRef.current();
            });
        };
        root.addEventListener("reset", onReset, true);
        return () => {
            root.removeEventListener("reset", onReset, true);
            window.clearTimeout(pending);
        };
    }, [hasField]);
    return (<TimePickerContext.Provider value={context}>
      <Popover open={open} onOpenChange={(next) => setOpen(next)}>
        {children === undefined ? (<>
            <TimePickerTrigger className={className} placeholder={placeholder}/>
            <TimePickerContent />
          </>) : (children)}
      </Popover>
      {hasField && (<input ref={(node) => {
                fieldRef.current = node;
                assignRef(inputRef, node);
            }} type="text" name={name} form={form} required={required} disabled={disabled} value={time ? formatTimeValue(time, granularity) : ""} onChange={() => { }} tabIndex={-1} aria-hidden="true" data-slot="time-picker-field" 
        /* A failed `required` check focuses this field; hand that to the control. */
        onFocus={(event) => {
                const target = focusTarget.current ??
                    columns.current?.querySelector(LIST_SELECTOR);
                if (target)
                    target.focus();
                else
                    event.currentTarget.blur();
            }} className="pointer-events-none absolute size-px max-w-px opacity-0"/>)}
    </TimePickerContext.Provider>);
}
function parseSeconds(value) {
    const time = parseTimeValue(value);
    return time ? toSeconds(time) : null;
}
/* -------------------------------------------------------------------------- */
/*                                  Triggers                                  */
/* -------------------------------------------------------------------------- */
const CLOCK_ICON = (<ClockIcon aria-hidden="true"/>);
/** The committed value as text, or the placeholder. For custom trigger content. */
export function TimePickerValue({ placeholder, className, ...props }) {
    const context = useTimePickerContext("TimePickerValue");
    return (<span id={`${context.id}-value`} data-slot="time-picker-value" data-placeholder={context.time ? undefined : ""} className={cn("truncate", className)} {...props}>
      {context.time
            ? context.format(context.time)
            : (placeholder ?? context.i18n.labels.placeholder)}
    </span>);
}
/* `normal-case` and `tracking-normal` undo sera's uppercase button text: the
   trigger reads as a field, not an action. */
const TRIGGER_CLASS = "justify-between font-normal normal-case tracking-normal tabular-nums data-placeholder:text-muted-foreground";
/** A shadcn Button that opens the picker. Children replace the value and icon. */
export function TimePickerTrigger({ className, variant = "outline", placeholder, children, ref, ...props }) {
    const context = useTimePickerContext("TimePickerTrigger");
    const labelledBy = props["aria-labelledby"] ?? context.labelledBy;
    const buttonProps = {
        variant,
        disabled: context.disabled,
        "aria-label": context.label,
        "aria-describedby": context.describedBy,
        ...(context.invalid && { "aria-invalid": true, "data-invalid": "" }),
        ...props,
        /* The value stays in the name: a label alone replaces a button's text. */
        "aria-labelledby": labelledBy
            ? `${labelledBy} ${context.id}-value`
            : undefined,
        id: context.id,
        ref: (node) => {
            context.registerFocusTarget(node);
            assignRef(ref, node);
        },
        "data-slot": "time-picker-trigger",
        "data-placeholder": context.time ? undefined : "",
        className: cn(TRIGGER_CLASS, className),
    };
    const content = children === undefined ? (<>
        <TimePickerValue placeholder={placeholder}/>
        <span data-icon="inline-end" aria-hidden="true" className="text-muted-foreground flex">
          {CLOCK_ICON}
        </span>
      </>) : (children);
    return (<PopoverTrigger id={context.id} render={<Button {...buttonProps}/>}>
      {content}
    </PopoverTrigger>);
}
/**
 * A typable field with a clock button that opens the picker. Text is read on
 * blur and Enter; ArrowUp and ArrowDown step to the next selectable time and
 * Alt+ArrowDown opens the popover.
 */
export function TimePickerInput({ className, placeholder, onBlur, onKeyDown, onChange, ref, ...props }) {
    const context = useTimePickerContext("TimePickerInput");
    const { grid, time } = context;
    /* `null` while the field shows the value rather than an edit in progress. */
    const [text, setText] = useState(null);
    const shown = text ?? (time ? context.format(time) : "");
    const mask = context.hourCycle === 12
        ? context.periodPosition === "start"
            ? "-- --:--"
            : "--:-- --"
        : context.granularity === "second"
            ? "--:--:--"
            : "--:--";
    const parse = (source) => {
        if (context.hourCycle === 24) {
            return parseTimeInput(source, { labels: context.i18n.labels });
        }
        /* No period typed: prefer the one on screen, but not over a time that
           only the other half of the day allows (2:30 with a morning minimum). */
        const period = time
            ? periodOf(time.hour)
            : context.firstEnabled
                ? periodOf(context.firstEnabled.hour)
                : "am";
        const options = { hourCycle: 12, labels: context.i18n.labels };
        const here = parseTimeInput(source, { ...options, period });
        const there = parseTimeInput(source, {
            ...options,
            period: period === "am" ? "pm" : "am",
        });
        if (!here || !there || sameTime(here, there))
            return here;
        const inBounds = (typed) => spanInWindow(grid, toSeconds(typed), toSeconds(typed));
        if (inBounds(here))
            return here;
        return inBounds(there) ? there : here;
    };
    const read = () => {
        if (text === null)
            return;
        setText(null);
        if (!text.trim())
            return context.commit(null);
        /* A custom formatValue may not parse back; unchanged text is no edit. */
        if (text === (time ? context.format(time) : ""))
            return;
        const typed = parse(text);
        if (!typed)
            return;
        const truncated = {
            hour: typed.hour,
            minute: context.granularity === "hour" ? 0 : typed.minute,
            second: context.granularity === "second" ? typed.second : 0,
        };
        /* Snaps to the steps as well as the bounds: an enabled time on the grid
           is its own nearest. */
        const next = nearestEnabled(grid, truncated);
        if (next)
            context.commit(next);
    };
    const clockProps = {
        size: "icon-xs",
        disabled: context.disabled,
        "aria-label": context.i18n.labels.openPicker,
        "data-slot": "time-picker-input-trigger",
    };
    return (<InputGroup data-slot="time-picker-input" data-disabled={context.disabled ? "" : undefined} className={className}>
      <InputGroupInput value={shown} placeholder={placeholder ?? mask} disabled={context.disabled} readOnly={context.readOnly} required={context.required} autoComplete="off" autoCorrect="off" autoCapitalize="off" spellCheck={false} aria-keyshortcuts="Alt+ArrowDown" aria-label={context.label} aria-labelledby={context.labelledBy} aria-describedby={context.describedBy} aria-invalid={context.invalid || undefined} className="tabular-nums" onChange={(event) => {
            onChange?.(event);
            setText(event.target.value);
        }} onBlur={(event) => {
            onBlur?.(event);
            read();
        }} onKeyDown={(event) => {
            onKeyDown?.(event);
            if (event.defaultPrevented)
                return;
            if (event.key === "Enter") {
                /* Flushed, so an implicit form submit reads the new value. */
                flushSync(() => read());
            }
            else if (event.key === "Escape" && text !== null) {
                event.preventDefault();
                setText(null);
            }
            else if (event.altKey && event.key === "ArrowDown") {
                event.preventDefault();
                read();
                context.setOpen(true);
            }
            else if ((event.key === "ArrowUp" || event.key === "ArrowDown") &&
                !event.altKey &&
                !context.readOnly) {
                event.preventDefault();
                const direction = event.key === "ArrowUp" ? 1 : -1;
                const from = (text !== null && parse(text)) || time;
                const next = from
                    ? stepEnabled(grid, from, direction)
                    : direction === 1
                        ? context.firstEnabled
                        : walkEnabled(grid, gridSize(grid) - 1, -1, true);
                setText(null);
                if (next)
                    context.commit(next);
            }
        }} {...props} id={context.id} ref={(node) => {
            context.registerFocusTarget(node);
            assignRef(ref, node);
        }}/>
      <InputGroupAddon align="inline-end">
        <PopoverTrigger render={<InputGroupButton {...clockProps}/>}>
          {CLOCK_ICON}
        </PopoverTrigger>
      </InputGroupAddon>
    </InputGroup>);
}
/* -------------------------------------------------------------------------- */
/*                                    Panel                                   */
/* -------------------------------------------------------------------------- */
const TABBABLE = 'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';
/**
 * The popover: columns and footer by default. Tab cycles inside it, as in a
 * date picker dialog, in both twins.
 */
export function TimePickerContent({ className, align = "start", onKeyDown, children, ...props }) {
    const context = useTimePickerContext("TimePickerContent");
    return (<PopoverContent align={align} aria-labelledby={context.labelledBy} aria-label={context.labelledBy
            ? undefined
            : (context.label ?? context.i18n.labels.panelLabel)} className={cn("w-auto gap-0 overflow-hidden p-0", className)} onKeyDown={(event) => {
            onKeyDown?.(event);
            if (event.defaultPrevented || event.key !== "Tab")
                return;
            if (event.altKey || event.ctrlKey || event.metaKey)
                return;
            const items = Array.from(event.currentTarget.querySelectorAll(TABBABLE));
            const active = event.currentTarget.ownerDocument.activeElement;
            const first = items[0];
            const last = items[items.length - 1];
            if (!event.shiftKey && active === last) {
                event.preventDefault();
                first?.focus();
            }
            else if (event.shiftKey && active === first) {
                event.preventDefault();
                last?.focus();
            }
        }} {...props}>
      <SurfaceContext.Provider value="popup">
        {children === undefined ? (<>
            <TimePickerColumns />
            <TimePickerFooter />
          </>) : (children)}
      </SurfaceContext.Provider>
    </PopoverContent>);
}
/**
 * The columns and the footer, rendered in place: put it straight inside a
 * `TimePicker`, with no trigger or content, for an always-open picker.
 */
export function TimePickerPanel({ className, children, ...props }) {
    const context = useTimePickerContext("TimePickerPanel");
    const inline = useContext(SurfaceContext) === "inline";
    return (<div role={inline ? "group" : undefined} aria-labelledby={inline ? context.labelledBy : undefined} aria-label={inline && !context.labelledBy
            ? (context.label ?? context.i18n.labels.panelLabel)
            : undefined} data-slot="time-picker-panel" data-disabled={context.disabled ? "" : undefined} className={cn("flex w-fit flex-col", className)} {...props}>
      {children === undefined ? (<>
          <TimePickerColumns />
          <TimePickerFooter />
        </>) : (children)}
    </div>);
}
/**
 * The row of columns: one per unit the picker needs by default. Always left
 * to right, because a time reads hour first in right-to-left text too.
 */
export function TimePickerColumns({ className, children, ref, ...props }) {
    const context = useTimePickerContext("TimePickerColumns");
    const { display, granularity } = context;
    const period = context.hourCycle === 12 && <TimePickerColumn type="period"/>;
    return (<div dir="ltr" data-slot="time-picker-columns" className={cn("flex divide-x", className)} {...props} ref={(node) => {
            context.registerColumns(node);
            assignRef(ref, node);
        }}>
      <span id={`${context.id}-current`} hidden>
        {display ? context.format(display) : context.i18n.labels.placeholder}
      </span>
      {children === undefined ? (<>
          {context.periodPosition === "start" && period}
          <TimePickerColumn type="hour"/>
          {granularity !== "hour" && <TimePickerColumn type="minute"/>}
          {granularity === "second" && <TimePickerColumn type="second"/>}
          {context.periodPosition === "end" && period}
        </>) : (children)}
    </div>);
}
const LIST_SELECTOR = '[data-slot="time-picker-column-list"]:not([aria-disabled="true"])';
/* Row height and list padding copy the shadcn Select item and Select group
   per style, as custom properties so a list is exactly N rows tall. Lyra's
   group has no padding; it gets 4px here so the focus ring never clips. */
const COLUMN_CLASS = "group/time-picker-column flex min-w-16 flex-1 flex-col [--time-picker-option-height:calc(var(--spacing)*7)] [--time-picker-list-padding:calc(var(--spacing)*1)]";
/* The shadcn Select label, centered, with a little more room on top so the
   header clears the surface edge. It gains contrast while its list has
   keyboard focus, which says which column the arrows move. */
const LABEL_CLASS = "text-muted-foreground text-center text-xs whitespace-nowrap transition-colors select-none group-has-focus-visible/time-picker-column:text-foreground px-1.5 pt-2 pb-1";
/* Five rows unless an ancestor sets `--time-picker-rows`; keep it odd so the
   selection can sit in the middle. The fade masks only an end with rows
   scrolled past it, so the first and last rows are never dimmed at rest;
   `--time-picker-fade-size` sets its depth. */
const LIST_CLASS = "group/time-picker-list relative flex h-[calc(var(--time-picker-option-height)*var(--time-picker-rows,5)+var(--spacing)*(var(--time-picker-rows,5)-1)+var(--time-picker-list-padding)*2)] flex-col gap-1 overflow-y-auto overscroll-contain px-2 py-(--time-picker-list-padding) outline-none [scrollbar-width:none] data-empty:focus-visible:outline-solid data-empty:focus-visible:outline-2 data-empty:focus-visible:-outline-offset-2 data-empty:focus-visible:outline-ring data-fade:[mask-image:linear-gradient(to_bottom,transparent,#000_var(--time-picker-fade-start,0px),#000_calc(100%-var(--time-picker-fade-end,0px)),transparent)] data-overflow-start:[--time-picker-fade-start:var(--time-picker-fade-size,var(--time-picker-option-height))] data-overflow-end:[--time-picker-fade-end:var(--time-picker-fade-size,var(--time-picker-option-height))] [&::-webkit-scrollbar]:hidden";
/* Radius and type follow the shadcn Select item, and the keyboard ring
   follows the shadcn Button's focus ring in each style; the list's padding
   leaves room for it. The filled pill for the value is this primitive's own:
   a select marks its choice with a check. */
const OPTION_CLASS = "flex h-(--time-picker-option-height) shrink-0 cursor-default items-center justify-center tabular-nums transition-[color,background-color,box-shadow] duration-100 select-none not-aria-selected:hover:bg-accent not-aria-selected:hover:text-accent-foreground aria-selected:bg-primary aria-selected:font-medium aria-selected:text-primary-foreground aria-disabled:pointer-events-none aria-disabled:opacity-50 forced-colors:aria-selected:bg-[Highlight] forced-colors:aria-selected:text-[HighlightText] forced-colors:group-focus-visible/time-picker-list:data-highlighted:outline-solid forced-colors:group-focus-visible/time-picker-list:data-highlighted:outline-2 group-focus-visible/time-picker-list:data-highlighted:ring-3 ring-ring/50 rounded-md text-sm";
/* Marks which ends of a list have rows scrolled out of view, for the fade.
   Written to the DOM directly: it changes every scroll frame and nothing
   renders from it. */
function syncOverflow(list) {
    list.toggleAttribute("data-overflow-start", list.scrollTop > 1);
    list.toggleAttribute("data-overflow-end", list.scrollTop + list.clientHeight < list.scrollHeight - 1);
}
/**
 * One unit as a listbox. Selection follows the keyboard, like a native wheel.
 * Renders nothing for a unit the granularity or the hour cycle leaves out.
 */
export function TimePickerColumn({ type, label, className, ...props }) {
    const context = useTimePickerContext("TimePickerColumn");
    const { display, grid, hourCycle, i18n, firstEnabled } = context;
    const baseId = useId();
    const listRef = useRef(null);
    const typeahead = useRef({ text: "", at: 0 });
    const listPeriod = display
        ? periodOf(display.hour)
        : firstEnabled
            ? periodOf(firstEnabled.hour)
            : "am";
    const displayHour = display?.hour;
    const displayMinute = display?.minute;
    /* Availability is the expensive part; labels are recomputed freely. */
    const flags = useMemo(() => {
        if (type === "period") {
            return [
                hasEnabled(grid, { period: "am" }),
                hasEnabled(grid, { period: "pm" }),
            ];
        }
        if (type === "hour") {
            return grid.hours.map((hour) => hasEnabled(grid, { hour }));
        }
        const values = type === "minute" ? grid.minutes : grid.seconds;
        return values.map((value) => hasEnabled(grid, {
            hour: displayHour,
            minute: type === "second" ? displayMinute : value,
            second: type === "second" ? value : undefined,
        }));
    }, [type, grid, displayHour, displayMinute]);
    const options = columnOptions(type, grid, flags, hourCycle, listPeriod, i18n);
    const current = display
        ? type === "period"
            ? periodOf(display.hour)
            : display[type]
        : undefined;
    const selectedIndex = options.findIndex((option) => option.value === current);
    const enabled = options.flatMap((option, index) => option.disabled ? [] : [index]);
    const highlightIndex = highlightFor(options, enabled, selectedIndex, current, firstEnabled && !display ? columnValueOf(firstEnabled, type) : undefined);
    const highlighted = highlightIndex === -1 ? undefined : options[highlightIndex];
    const optionId = (option) => `${baseId}-${option.value}`;
    const highlightedId = highlighted ? optionId(highlighted) : undefined;
    const interactive = !context.disabled;
    const editable = interactive && !context.readOnly;
    /* Centers the highlighted row, instantly, whenever it changes, and again
       when the list resizes: rows take their height from the style, which can
       settle after mount. `offsetTop` ignores the popup's zoom-in transform;
       `scrollIntoView` would not, and would scroll the page too. */
    useLayoutEffect(() => {
        const list = listRef.current;
        if (!list)
            return;
        const center = () => {
            const option = highlightedId
                ? list.ownerDocument.getElementById(highlightedId)
                : null;
            if (option) {
                list.scrollTop =
                    option.offsetTop - (list.clientHeight - option.offsetHeight) / 2;
            }
            syncOverflow(list);
        };
        center();
        if (typeof ResizeObserver === "undefined")
            return;
        const observer = new ResizeObserver(center);
        observer.observe(list);
        return () => observer.disconnect();
    }, [highlightedId]);
    const hidden = (type === "period" && hourCycle !== 12) ||
        (type === "minute" && context.granularity === "hour") ||
        (type === "second" && context.granularity !== "second");
    if (hidden)
        return null;
    const pick = (option) => {
        if (option.disabled || !editable)
            return;
        /* Aim from the last goal while the value is still what it produced, so
           09:15 through a clamped 08:30 comes back to 09:15, not 09:30. */
        const kept = context.getGoal();
        const base = kept && sameTime(kept.result, display)
            ? kept.goal
            : (display ?? { hour: 0, minute: 0, second: 0 });
        const target = option.value === "am" || option.value === "pm"
            ? { ...base, hour: (base.hour % 12) + (option.value === "pm" ? 12 : 0) }
            : { ...base, [type]: option.value };
        const filter = type === "period"
            ? { period: option.value }
            : { [type]: option.value };
        const time = nearestEnabled(grid, target, filter);
        if (!time)
            return;
        context.setGoal({ goal: target, result: time });
        context.select(time);
    };
    const onKeyDown = (event) => {
        if (event.ctrlKey || event.metaKey || event.nativeEvent.isComposing)
            return;
        if (event.altKey) {
            if (event.key === "ArrowUp" && context.open) {
                event.preventDefault();
                context.confirm();
            }
            return;
        }
        /* Where the arrows start: the selected row, between rows for a value
           off the steps, and just short of the highlight when empty. */
        const down = event.key === "ArrowDown" || event.key === "PageDown";
        let position = selectedIndex;
        if (position === -1) {
            const above = typeof current === "number"
                ? options.findIndex((option) => typeof option.value === "number" && option.value > current)
                : -1;
            position =
                typeof current === "number"
                    ? (above === -1 ? options.length : above) - 0.5
                    : highlightIndex === -1
                        ? -0.5
                        : highlightIndex + (down ? -0.5 : 0.5);
        }
        const move = (index) => {
            event.preventDefault();
            if (index !== undefined)
                pick(options[index]);
        };
        const last = enabled[enabled.length - 1];
        switch (event.key) {
            case "ArrowDown":
                return move(enabled.find((index) => index > position));
            case "ArrowUp":
                return move(findLast(enabled, (index) => index < position));
            case "Home":
                return move(enabled[0]);
            case "End":
                return move(last);
            case "PageDown":
                return move(enabled.find((index) => index >= position + 5) ?? last);
            case "PageUp":
                return move(findLast(enabled, (index) => index <= position - 5) ?? enabled[0]);
            case "ArrowLeft":
            case "ArrowRight": {
                event.preventDefault();
                const lists = Array.from(context.getColumns()?.querySelectorAll(LIST_SELECTOR) ??
                    []);
                const at = lists.indexOf(event.currentTarget);
                lists[at + (event.key === "ArrowRight" ? 1 : -1)]?.focus();
                return;
            }
            case " ":
                event.preventDefault();
                if (highlighted && highlightIndex !== selectedIndex)
                    pick(highlighted);
                return;
            case "Enter":
                event.preventDefault();
                if (highlighted && highlightIndex !== selectedIndex)
                    pick(highlighted);
                return context.confirm();
            case "Escape":
                /* Inline, Escape drops a draft; in the popover it closes it. */
                if (!context.open && context.hasDraft) {
                    event.preventDefault();
                    event.stopPropagation();
                    context.discardDraft();
                }
                return;
        }
        const key = normalizeTyped(event.key);
        if (key.length !== 1)
            return;
        if (type === "period") {
            const found = enabled.filter((index) => {
                const option = options[index];
                return (option.value === (key === "a" ? "am" : key === "p" ? "pm" : "") ||
                    normalizeTyped(option.label).startsWith(key));
            });
            if (found.length === 0)
                return;
            /* The same letter again moves to the next match. */
            move(found[(found.indexOf(highlightIndex) + 1) % found.length]);
            return;
        }
        if (!/\d/.test(key))
            return;
        /* Two digits within a second read as one number: 1 then 4 is 14. */
        const buffer = typeahead.current;
        const fresh = event.timeStamp - buffer.at > 1000;
        let typed = !fresh && buffer.text.length === 1 ? buffer.text + key : key;
        const find = (text) => options.findIndex((option) => !option.disabled && option.typed === Number(text));
        let index = find(typed);
        if (index === -1 && typed.length === 2) {
            typed = key;
            index = find(typed);
        }
        if (index === -1) {
            /* "3" on a 15 minute step reaches 30. */
            index = options.findIndex((option) => !option.disabled &&
                option.typed !== null &&
                pad(option.typed).startsWith(typed));
        }
        typeahead.current = { text: typed, at: event.timeStamp };
        if (index !== -1)
            move(index);
    };
    const headerId = `${baseId}-label`;
    return (<div data-slot="time-picker-column" data-type={type} className={cn(COLUMN_CLASS, className)} {...props}>
      <div id={headerId} data-slot="time-picker-column-label" className={LABEL_CLASS}>
        {label ?? i18n.labels[type]}
      </div>
      <div ref={listRef} role="listbox" aria-labelledby={headerId} aria-describedby={`${context.id}-current`} aria-activedescendant={highlightedId} aria-disabled={context.disabled || undefined} aria-readonly={context.readOnly || undefined} tabIndex={interactive ? 0 : -1} data-slot="time-picker-column-list" data-empty={highlighted ? undefined : ""} data-fade={context.fade ? "" : undefined} onKeyDown={interactive ? onKeyDown : undefined} onScroll={(event) => syncOverflow(event.currentTarget)} className={LIST_CLASS}>
        {options.map((option, index) => (<div key={option.value} id={optionId(option)} role="option" aria-selected={index === selectedIndex} aria-disabled={option.disabled || undefined} data-highlighted={index === highlightIndex ? "" : undefined} data-slot="time-picker-option" onClick={editable ? () => pick(option) : undefined} className={OPTION_CLASS}>
            {option.label}
          </div>))}
      </div>
    </div>);
}
function columnValueOf(time, type) {
    return type === "period" ? periodOf(time.hour) : time[type];
}
function columnOptions(type, grid, flags, hourCycle, period, i18n) {
    const { formatSegment } = i18n.functions;
    if (type === "period") {
        return ["am", "pm"].map((value, index) => ({
            value,
            label: i18n.labels[value],
            typed: null,
            disabled: !flags[index],
        }));
    }
    if (type === "hour") {
        return grid.hours.flatMap((hour, index) => {
            if (hourCycle === 12 && periodOf(hour) !== period)
                return [];
            const shown = hourCycle === 12 ? hour % 12 || 12 : hour;
            return [
                {
                    value: hour,
                    label: formatSegment(shown, "hour"),
                    typed: shown,
                    disabled: !flags[index],
                },
            ];
        });
    }
    const values = type === "minute" ? grid.minutes : grid.seconds;
    return values.map((value, index) => ({
        value,
        label: formatSegment(value, type),
        typed: value,
        disabled: !flags[index],
    }));
}
/**
 * The row the keyboard sits on: the selection; for a value off the steps
 * the enabled row below it; when empty, the first enabled time's row.
 */
function highlightFor(options, enabled, selectedIndex, current, first) {
    if (selectedIndex !== -1)
        return selectedIndex;
    if (typeof current === "number") {
        const below = findLast(enabled, (index) => {
            const value = options[index].value;
            return typeof value === "number" && value < current;
        });
        return below ?? enabled[0] ?? -1;
    }
    const preferred = enabled.find((index) => options[index].value === first);
    return preferred ?? enabled[0] ?? -1;
}
/* `Array.prototype.findLast` is ES2023, newer than many consumers' `lib`. */
function findLast(items, test) {
    for (let index = items.length - 1; index >= 0; index--) {
        if (test(items[index]))
            return items[index];
    }
    return undefined;
}
/* -------------------------------------------------------------------------- */
/*                                   Footer                                   */
/* -------------------------------------------------------------------------- */
/* Padding keeps the buttons clear of the popover's corner radius per style. */
const FOOTER_CLASS = "flex items-center justify-between gap-2 border-t p-1.5";
/** The action row. Without children: Now and Clear, plus OK in a popover or under `requireConfirm`. */
export function TimePickerFooter({ className, children, ...props }) {
    const context = useTimePickerContext("TimePickerFooter");
    const popup = useContext(SurfaceContext) === "popup";
    return (<div data-slot="time-picker-footer" className={cn(FOOTER_CLASS, className)} {...props}>
      {children === undefined ? (<>
          <TimePickerNow />
          <TimePickerClear />
          {(popup || context.requireConfirm) && <TimePickerConfirm />}
        </>) : (children)}
    </div>);
}
/** Sets the current time, floored to the steps and moved inside the bounds. */
export function TimePickerNow({ variant = "ghost", size = "sm", onClick, children, ...props }) {
    const context = useTimePickerContext("TimePickerNow");
    return (<Button type="button" variant={variant} size={size} disabled={context.disabled || context.readOnly} data-slot="time-picker-now" onClick={(event) => {
            onClick?.(event);
            if (!event.defaultPrevented)
                pickNow(context);
        }} {...props}>
      {children === undefined ? context.i18n.labels.now : children}
    </Button>);
}
/** Empties the value, then hands focus to the first column. */
export function TimePickerClear({ variant = "ghost", size = "sm", className, onClick, children, ...props }) {
    const context = useTimePickerContext("TimePickerClear");
    return (<Button type="button" variant={variant} size={size} disabled={context.disabled || context.readOnly} data-slot="time-picker-clear" className={cn("text-muted-foreground", className)} onClick={(event) => {
            onClick?.(event);
            if (event.defaultPrevented)
                return;
            context.select(null);
            context
                .getColumns()
                ?.querySelector(LIST_SELECTOR)
                ?.focus({ preventScroll: true });
        }} {...props}>
      {children === undefined ? context.i18n.labels.clear : children}
    </Button>);
}
/** Commits a pending draft and closes the popover. */
export function TimePickerConfirm({ variant, size = "sm", onClick, children, ...props }) {
    const context = useTimePickerContext("TimePickerConfirm");
    return (<Button type="button" variant={variant ?? (context.requireConfirm ? "default" : "secondary")} size={size} disabled={context.disabled} data-slot="time-picker-confirm" onClick={(event) => {
            onClick?.(event);
            if (!event.defaultPrevented)
                context.confirm();
        }} {...props}>
      {children === undefined ? context.i18n.labels.confirm : children}
    </Button>);
}
