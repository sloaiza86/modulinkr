"use client";
import * as React from "react";
import { cn } from "@/lib/utils.ts";
import { Combobox, ComboboxContent, ComboboxEmpty, ComboboxInput, ComboboxItem, ComboboxList, ComboboxTrigger, ComboboxValue, } from "@/interface/controls/components/ui/combobox.jsx";
import { Button } from "@/components/ui/button.tsx";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group.tsx";
import copy from "@/review/users-copy.catalog.ts";
import { countryOptions, formatAsYouType, formatPhone, fromE164, toE164, } from "@/components/identity/phone.ts";
function textFor(value, country) {
    if (!value)
        return "";
    const own = fromE164(value);
    return own.country === country ? own.national : formatPhone(value);
}
const fold = (text) => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
function matches(option, query) {
    const wanted = fold(query.trim());
    if (!wanted)
        return true;
    const digits = wanted.replace(/^\+/, "");
    if (/^\d+$/.test(digits))
        return option.callingCode.startsWith(digits);
    return fold(option.name).includes(wanted) || option.code.toLowerCase() === wanted;
}
function PhoneInput(props) {
    const { value, defaultValue, onValueChange, country: countryProp, defaultCountry, onCountryChange, locale = "es", className, disabled, onBlur, name, ...inputProps } = props;
    const controlled = "value" in props;
    const [internal, setInternal] = React.useState(defaultValue);
    const current = controlled ? value : internal;
    const [internalCountry, setInternalCountry] = React.useState(() => (current ? fromE164(current).country : undefined) ?? defaultCountry ?? "ES");
    const countryControlled = countryProp !== undefined;
    const country = countryProp ?? internalCountry;
    const [text, setText] = React.useState(() => textFor(current, country));
    const [seen, setSeen] = React.useState(current);
    if (current !== seen) {
        setSeen(current);
        if (toE164(text, country) !== (current ?? null)) {
            const own = current ? fromE164(current).country : undefined;
            const next = own && !countryControlled ? own : country;
            if (next !== internalCountry && !countryControlled)
                setInternalCountry(next);
            setText(textFor(current, next));
        }
    }
    const options = React.useMemo(() => countryOptions(locale), [locale]);
    const selected = options.find((option) => option.code === country) ?? null;
    function report(next) {
        if (next === current)
            return;
        if (!controlled)
            setInternal(next);
        onValueChange?.(next);
    }
    function moveCountry(next) {
        if (next === country)
            return;
        if (!countryControlled)
            setInternalCountry(next);
        onCountryChange?.(next);
    }
    function handleChange(event) {
        const input = event.currentTarget;
        const raw = input.value;
        const typedType = event.nativeEvent.inputType ?? "";
        const number = toE164(raw, country);
        const own = number ? fromE164(number).country : undefined;
        if (number && own && /^\s*(\+|00)/.test(raw)) {
            moveCountry(own);
            setText(own === country || !countryControlled ? fromE164(number).national : formatAsYouType(raw, country));
        }
        else {
            const atEnd = input.selectionStart === raw.length;
            setText(atEnd && !typedType.startsWith("delete") ? formatAsYouType(raw, country) : raw);
        }
        report(number ?? undefined);
    }
    function chooseCountry(next) {
        moveCountry(next);
        report(toE164(text, next) ?? undefined);
    }
    return (<InputGroup data-slot="phone-input" data-country={country} data-disabled={disabled || undefined} className={cn("min-w-0", className)}>
      <InputGroupAddon align="inline-start">
        <Combobox items={options} value={selected} onValueChange={(option) => { if (option)
        chooseCountry(option.code); }} itemToStringLabel={(option) => `${option.code} +${option.callingCode}`} isItemEqualToValue={(a, b) => a.code === b.code} filter={matches} autoHighlight disabled={disabled}>
          <ComboboxTrigger render={<Button variant="ghost" size="sm"/>} aria-label={copy.photo.country} disabled={disabled}>
            <ComboboxValue>{(option) => option ? <span dir="ltr">{option.code} +{option.callingCode}</span> : null}</ComboboxValue>
          </ComboboxTrigger>
          <ComboboxContent className="w-72 accountCountry46">
            <ComboboxInput showTrigger={false} placeholder={copy.photo.searchCountry} aria-label={copy.photo.searchCountry}/>
            <ComboboxEmpty>{copy.photo.noCountry}</ComboboxEmpty>
            <ComboboxList>{(option) => <ComboboxItem key={option.code} value={option}><span className="truncate">{option.name}</span><bdi dir="ltr" className="ml-auto">+{option.callingCode}</bdi></ComboboxItem>}</ComboboxList>
          </ComboboxContent>
        </Combobox>
      </InputGroupAddon>
      <InputGroupInput type="tel" inputMode="tel" autoComplete="tel" disabled={disabled} value={text} onChange={handleChange} onBlur={(event) => { const number = toE164(text, country); setText(number ? textFor(number, country) : formatAsYouType(text, country)); onBlur?.(event); }} {...inputProps}/>
      {name ? <input type="hidden" name={name} value={current ?? ""} disabled={disabled} form={inputProps.form}/> : null}
    </InputGroup>);
}
export { PhoneInput };
