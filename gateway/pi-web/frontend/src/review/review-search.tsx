import { useLayoutEffect, useRef, useState } from "react";
import { SearchIcon } from "lucide-react";
import { Field, FieldLabel } from "@/components/ui/field";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";

export function ReviewSearch({ id, label, placeholder = label, value, onValueChange }: {
  id: string;
  label: string;
  placeholder?: string;
  value: string;
  onValueChange: (value: string) => void;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [showLabel, setShowLabel] = useState(false);

  useLayoutEffect(() => {
    const field = input.current;
    if (!field) return;
    const context = document.createElement("canvas").getContext("2d");
    const measure = () => {
      if (!context || !field.clientWidth) return;
      const style = getComputedStyle(field);
      context.font = `${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
      const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
      // Se reserva un espacio para el control nativo que borra la búsqueda.
      const available = field.clientWidth - padding - parseFloat(style.fontSize);
      setShowLabel(context.measureText(placeholder).width > available);
    };
    const observer = new ResizeObserver(measure);
    observer.observe(field);
    measure();
    let disposed = false;
    void document.fonts.ready.then(() => { if (!disposed) measure() });
    return () => { disposed = true; observer.disconnect() };
  }, [placeholder]);

  return <Field>
    <FieldLabel htmlFor={id} className={showLabel ? "max-w-full wrap-anywhere" : "sr-only"}>{label}</FieldLabel>
    <InputGroup>
      <InputGroupAddon><SearchIcon /></InputGroupAddon>
      <InputGroupInput ref={input} id={id} type="search" placeholder={showLabel ? undefined : placeholder} value={value}
        onChange={event => onValueChange(event.target.value)} />
    </InputGroup>
  </Field>;
}
