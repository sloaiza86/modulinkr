import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion, useReducedMotion } from 'framer-motion';
import { Trash2Icon, CameraIcon, ImageIcon, RotateCcwIcon, UploadIcon } from 'lucide-react';
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar.tsx";
import { Button } from "@/components/ui/button.tsx";
import { Field, FieldDescription, FieldError, FieldLabel } from "@/components/ui/field.tsx";
import { Progress, ProgressLabel } from "@/interface/controls/components/ui/progress.jsx";
import { activeLocale } from "@/lib/locale.ts";
import { cn } from "@/lib/utils.ts";
import copy from "@/review/users-copy.catalog.ts";
export function UserAvatar({ name, photo, large = false }) {
    return <Avatar className={large ? 'size-16' : 'size-10'}>
    {photo && <AvatarImage src={photo} alt=""/>}
    <AvatarFallback className={cn("bg-chart-1/15 font-semibold text-foreground", large && "text-lg")}>{name.trim().split(/[\s.]+/).slice(0, 2).map(part => part[0]).join('').toLocaleUpperCase(activeLocale) || '?'}</AvatarFallback>
  </Avatar>;
}
// Adapta la zona de carga, estados y movimiento de Animated File Upload de EasyUI.
// El lector prepara una imagen local; no simula una transferencia al servidor.
export function UserPhoto({ name, username, value, disabled, onChange, onBusyChange }) {
    const [expanded, setExpanded] = useState(false), [dragOver, setDragOver] = useState(false);
    const [progress, setProgress] = useState(null), [error, setError] = useState('');
    const [filename, setFilename] = useState('');
    const fileInput = useRef(null), lastFile = useRef(null), reader = useRef(null);
    const generation = useRef(0), reducedMotion = useReducedMotion();
    useEffect(() => () => { generation.current++; reader.current?.abort(); onBusyChange?.(false); }, [onBusyChange]);
    const busy = progress !== null;
    const prepare = (file) => {
        if (!file || disabled)
            return;
        const current = ++generation.current;
        reader.current?.abort();
        setError('');
        setFilename(file.name);
        lastFile.current = file;
        if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 2 * 1024 * 1024 || !file.size) {
            setProgress(null);
            onBusyChange?.(false);
            setError(copy.photo.invalid);
            return;
        }
        setProgress(0);
        onBusyChange?.(true);
        const input = new FileReader();
        reader.current = input;
        const finish = () => { if (current === generation.current) {
            setProgress(null);
            onBusyChange?.(false);
        } };
        input.onprogress = event => { if (event.lengthComputable && current === generation.current)
            setProgress(Math.round(event.loaded / event.total * 100)); };
        input.onerror = () => { if (current === generation.current) {
            setError(copy.photo.error);
            finish();
        } };
        input.onload = () => {
            if (current !== generation.current)
                return;
            const src = String(input.result), image = new Image();
            image.onload = () => { if (current === generation.current) {
                onChange(src);
                finish();
            } };
            image.onerror = () => { if (current === generation.current) {
                setError(copy.photo.error);
                finish();
            } };
            image.src = src;
        };
        input.readAsDataURL(file);
    };
    return <Field data-account-photo46="" data-invalid={!!error || undefined}>
    {!username && <FieldLabel>{copy.photo.title}</FieldLabel>}
    <div className={cn("flex flex-wrap items-center gap-4", username && "rounded-xl border bg-muted/25 p-4")}>
      <div className={cn("flex min-w-0 items-center gap-3", username && "basis-full sm:flex-1")}>
        <div aria-hidden={username ? true : undefined}><UserAvatar name={name} photo={value} large/></div>
        {username && <div className="min-w-0">
          <p className="break-words text-lg font-semibold">{name}</p>
          {name !== username && <p className="break-words text-sm text-muted-foreground">{username}</p>}
        </div>}
      </div>
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" disabled={disabled || busy} onClick={() => { setExpanded(true); requestAnimationFrame(() => fileInput.current?.click()); }}><CameraIcon data-icon="inline-start" aria-hidden="true"/>{copy.photo.change}</Button>
          {(!username || value) && <Button type="button" variant="ghost" disabled={disabled || busy || !value} onClick={() => { onChange(''); setError(''); setFilename(''); setExpanded(false); }}><Trash2Icon data-icon="inline-start" aria-hidden="true"/>{copy.photo.remove}</Button>}
        </div>
        {username && <FieldDescription className="text-xs">{copy.photo.hint}</FieldDescription>}
      </div>
    </div>
    {!username && <FieldDescription>{copy.photo.hint}</FieldDescription>}
    <input ref={fileInput} type="file" accept="image/jpeg,image/png,image/webp" className="hidden" disabled={disabled || busy} aria-label={copy.photo.choose} onChange={event => { prepare(event.target.files?.[0]); event.target.value = ''; }}/>
    <AnimatePresence initial={false}>{expanded && <motion.div key="uploader" initial={reducedMotion ? false : { opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ type: 'spring', stiffness: 380, damping: 30, mass: 0.5 }} className="flex max-w-xl flex-col gap-3">
      <motion.div animate={reducedMotion ? undefined : { scale: dragOver ? 1.01 : 1 }} transition={{ type: 'spring', stiffness: 380, damping: 30, mass: 0.5 }} onDragOver={event => { event.preventDefault(); if (!disabled && !busy)
            setDragOver(true); }} onDragLeave={() => setDragOver(false)} onDrop={event => { event.preventDefault(); setDragOver(false); if (!busy)
            prepare(event.dataTransfer.files[0]); }}>
        <Button type="button" variant="outline" disabled={disabled || busy} className={cn('h-auto w-full flex-col gap-2 border-dashed p-6', dragOver && 'bg-muted')} onClick={() => fileInput.current?.click()}>
          <UploadIcon data-icon="inline-start"/><span>{copy.photo.drop}</span><span>{copy.photo.choose}</span>
        </Button>
      </motion.div>
      {filename && <div className="flex min-w-0 items-center gap-2 text-sm"><ImageIcon className="size-4 shrink-0" aria-hidden="true"/><span className="break-all">{filename}</span></div>}
      {busy && <Progress value={progress}><ProgressLabel>{copy.photo.reading}</ProgressLabel></Progress>}
      {error ? <><FieldError>{error}</FieldError><Button type="button" variant="outline" disabled={disabled || busy} onClick={() => prepare(lastFile.current ?? undefined)}><RotateCcwIcon data-icon="inline-start"/>{copy.photo.retry}</Button></> : filename && !busy && <FieldDescription role="status">{copy.photo.pending}</FieldDescription>}
    </motion.div>}</AnimatePresence>
  </Field>;
}
