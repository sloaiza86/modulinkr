import { localizedDateFormat } from "@/lib/locale.ts";
import { useState } from 'react';
import { calendarLocale } from "@/lib/calendar-locale.ts";
import { CalendarIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Popover, PopoverTrigger, PopoverContent } from "@/interface/controls/components/ui/popover.jsx";
import { Calendar } from "@/components/ui/calendar.tsx";
import { TimePicker, TimePickerInput, TimePickerContent } from "@/interface/controls/components/reui/time-picker.jsx";
import copy from "@/review/firmware-campaign-copy.catalog";
import reviewCopy from "@/review/review-copy.catalog.ts";
export function DateField({ id, label, value, onChange }) {
    const [open, setOpen] = useState(false);
    const parsed = value ? new Date(value + 'T12:00:00') : undefined;
    return <Field><FieldLabel htmlFor={id}>{label}</FieldLabel><Popover open={open} onOpenChange={setOpen}><PopoverTrigger render={<Button id={id} type="button" variant="outline" className="justify-start"/>}><CalendarIcon data-icon="inline-start" aria-hidden="true"/>{parsed ? localizedDateFormat({ dateStyle: 'medium' }).format(parsed) : copy.dateRequired}</PopoverTrigger><PopoverContent className="w-auto p-0"><Calendar className="schedule-calendar" locale={calendarLocale} labels={{ labelNav: () => copy.calendarNavigation, labelPrevious: () => copy.previousMonth, labelNext: () => copy.nextMonth, labelDayButton: date => localizedDateFormat({ dateStyle: 'full' }).format(date) }} mode="single" selected={parsed} defaultMonth={parsed} onSelect={date => { if (date) {
        onChange(`${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`);
        setOpen(false);
    } }}/></PopoverContent></Popover></Field>;
}
export function TimeField({ id, label, value, onChange }) {
    return <Field><FieldLabel htmlFor={id}>{label}</FieldLabel>
    <TimePicker id={id} value={value} onValueChange={value => onChange(value ?? '')} hourCycle={24} granularity="minute" required i18n={{ labels: reviewCopy.visualization.timePicker }}>
      <TimePickerInput /><TimePickerContent />
    </TimePicker>
  </Field>;
}
