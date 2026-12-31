import photo from "@/assets/plant.png";
import { PlusIcon, ArchiveRestoreIcon } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { Button } from "@/components/ui/button.tsx";
import { Card, CardContent, CardFooter, CardHeader, CardTitle } from "@/components/ui/card.tsx";
import { LicenseDocuments } from "@/interface/access/components/license-documents.jsx";
import { Field, FieldLabel } from "@/components/ui/field.tsx";
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/interface/access/components/ui/select.jsx";
import { getBackupCopy } from "@/setup/backup-copy";
import { locales } from "@/setup/setup-client";
function SetupLicense({ copy, locale, onBack, onContinue }) {
    const title = useRef(null);
    useEffect(() => { title.current?.focus(); }, []);
    return <Card aria-labelledby="setup-license-title" className="min-w-0 [--card-spacing:--spacing(5)] sm:[--card-spacing:--spacing(8)]">
    <CardHeader>
      <CardTitle><h1 ref={title} tabIndex={-1} id="setup-license-title" className="text-2xl font-semibold tracking-tight outline-none">{copy.license.title}</h1></CardTitle>
    </CardHeader>
    <CardContent className="min-w-0">
      <p className="mb-3 text-sm leading-relaxed">{copy.license.terms} {copy.license.warranty}</p>
      <LicenseDocuments locale={locale} installation/>
    </CardContent>
    <CardFooter className="flex-wrap justify-end gap-2 py-4 sm:py-5">
      <Button type="button" variant="outline" onClick={onBack}>{copy.back}</Button>
      <Button type="button" onClick={onContinue}>{copy.continue}</Button>
    </CardFooter>
  </Card>;
}
export function SetupEntry({ copy, locale, onLocale, onSelect }) {
    const backup = getBackupCopy(locale || 'es');
    const [pending, setPending] = useState(null);
    const selected = useRef(null);
    useEffect(() => {
        if (pending)
            selected.current = pending;
        else if (selected.current)
            document.getElementById(`setup-entry-${selected.current}`)?.focus();
    }, [pending]);
    if (pending && locale)
        return <SetupLicense key={locale} copy={copy} locale={locale} onBack={() => setPending(null)} onContinue={() => onSelect(pending)}/>;
    return <div className="welcome49"><div className="welcomePair49"><Card aria-labelledby="setup-entry-title" className="mx-auto w-full max-w-md [--card-spacing:--spacing(5)] sm:[--card-spacing:--spacing(8)]">
    <CardHeader>
      <CardTitle><h1 id="setup-entry-title" className="text-2xl font-semibold tracking-tight">{copy.title}</h1></CardTitle>
    </CardHeader>
    <CardContent className="grid min-w-0 gap-5">
      <Field>
        <FieldLabel htmlFor="setup-entry-language">{copy.language}</FieldLabel>
        <Select items={locales} value={locale} onValueChange={value => { if (value)
        onLocale(value); }}>
          <SelectTrigger id="setup-entry-language" className="w-full"><SelectValue placeholder={copy.selectLanguage}/></SelectTrigger>
          <SelectContent align="start" alignItemWithTrigger={false}>
            <SelectGroup>{Object.entries(locales).map(([key, value]) => <SelectItem key={key} value={key}>{value}</SelectItem>)}</SelectGroup>
          </SelectContent>
        </Select>
      </Field>
      <div className="grid gap-2">
        <Button type="button" className="h-auto min-h-8 whitespace-normal py-1.5" disabled={!locale} id="setup-entry-new" onClick={() => setPending('new')}><PlusIcon aria-hidden/>{backup.newInstallation}</Button>
        <Button type="button" variant="outline" className="h-auto min-h-8 whitespace-normal py-1.5" disabled={!locale} id="setup-entry-restore" onClick={() => setPending('restore')}><ArchiveRestoreIcon aria-hidden/>{backup.restoreBackup}</Button>
      </div>
    </CardContent>
  </Card><img className="welcomePhoto49" alt="" fetchPriority="high" src={photo}/></div></div>;
}
