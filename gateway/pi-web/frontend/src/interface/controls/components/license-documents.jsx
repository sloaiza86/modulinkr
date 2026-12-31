import { ExternalLinkIcon } from 'lucide-react';
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion.tsx";
import { ScrollArea } from "@/components/ui/scroll-area.tsx";
import { buttonVariants } from "@/components/ui/button-variants.ts";
import { cn } from "@/lib/utils.ts";
import { setupCopy } from "@/setup/setup-copy";
import terms from "../../../../../../../LICENSE?raw";
import licensing from "../../../../../../../LICENSING.md?raw";
import thirdParty from "../../../../../../../THIRD_PARTY_NOTICES.md?raw";
import firmware from "../../../../../../../licensing/firmware-notices.txt?url";
import frontend from "../../../../../../../licensing/frontend-notices.txt?url";
import python from "../../../../../../../licensing/python-notices.txt?url";
import platform from "../../../../../../../licensing/platform-notices.txt?url";
import keycloak from "../../../../../../../licensing/keycloak-notices.txt?url";
const notices = { firmware, frontend, python, platform, keycloak };
const translations = import.meta.glob('../../../../../../../licensing/translations/*/{LICENSING,THIRD_PARTY_NOTICES}.md', {
    import: 'default', query: '?raw', eager: true,
});
function documentFor(locale, file, original) {
    return translations[`../../../../../../../licensing/translations/${locale}/${file}.md`] ?? original;
}
// Los documentos revisados solo utilizan enlaces, negrita y nombres de archivo.
// Se conserva el texto de las referencias al repositorio, sin interpretar HTML.
function inline(text) {
    return text.split(/(\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*|`[^`]+`)/g).map((part, index) => {
        const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(part);
        if (link) {
            const label = link[1].replaceAll('`', '');
            return link[2].startsWith('https://')
                ? <a key={index} target="_blank" rel="noopener noreferrer" href={link[2]}>{label}</a> : label;
        }
        if (part.startsWith('**'))
            return <strong key={index}>{part.slice(2, -2)}</strong>;
        if (part.startsWith('`'))
            return <code key={index}>{part.slice(1, -1)}</code>;
        return part;
    });
}
function LegalText({ text }) {
    return text.trim().split(/\n\n+/).map((block, index) => {
        if (block.startsWith('# ') || block.includes('translations/README.md)') || block.includes('](../README.md)'))
            return null;
        if (block.startsWith('##'))
            return <h3 key={index} className="mt-5 mb-2 font-semibold">{block.replace(/^#+ /, '')}</h3>;
        // Las filas de la guía se leen como definiciones para que no haya que desplazarse en horizontal.
        if (block.startsWith('|')) {
            const [head, , ...rows] = block.split('\n').map(row => row.slice(1, -1).split('|').map(cell => cell.trim()));
            return <dl key={index} className="mb-4 divide-y border-y">
        {rows.map(([name, ...values], row) => <div key={row} className="space-y-1 py-3">
          <dt className="font-medium">{inline(name)}</dt>
          {values.map((value, col) => <dd key={col}>
            {values.length > 1 && <span className="mr-2 text-muted-foreground">{head[col + 1]}</span>}
            {inline(value)}
          </dd>)}
        </div>)}
      </dl>;
        }
        return <p key={index}>{inline(block)}</p>;
    });
}
function DocumentPanel({ title, text, lang, original = false }) {
    return <ScrollArea className="h-[clamp(10rem,40svh,22rem)] min-w-0 rounded-lg border">
    <article lang={lang} aria-label={title} className="min-w-0 p-4 text-sm leading-relaxed select-text [overflow-wrap:anywhere]">
      {original ? text.trim().split(/\n\n+/).map((block, i) => <p key={i}>{block}</p>) : <LegalText text={text}/>}
    </article>
  </ScrollArea>;
}
export function LicenseDocuments({ locale, installation = false }) {
    const copy = setupCopy[locale].license;
    const documents = [
        { id: 'model', label: copy.model, name: 'LICENSING', english: licensing },
        { id: 'notices', label: copy.notices, name: 'THIRD_PARTY_NOTICES', english: thirdParty },
    ];
    return <Accordion key={locale} defaultValue={installation ? ['agpl'] : []} className="min-w-0">
    <AccordionItem value="agpl">
      <AccordionTrigger>{copy.original}</AccordionTrigger>
      <AccordionContent>
        <DocumentPanel title={copy.original} text={terms} lang="en" original/>
      </AccordionContent>
    </AccordionItem>
    {documents.map(doc => {
            const localized = documentFor(locale, doc.name, doc.english);
            const translated = locale !== 'en' && localized !== doc.english;
            return <AccordionItem key={doc.id} value={doc.id}>
        <AccordionTrigger>{doc.label}</AccordionTrigger>
        <AccordionContent>
          {doc.id === 'notices' && <div className="mb-3">
            <p className="text-muted-foreground">{copy.noticeHint}</p>
            <ul className="grid gap-x-4 sm:grid-cols-2">
              {Object.keys(notices).map(name => <li key={name}>
                <a className={cn(buttonVariants({ variant: 'link' }), 'h-auto min-h-9 justify-start gap-1 px-0 py-1 whitespace-normal')} href={notices[name]} target="_blank" rel="noopener noreferrer">
                  {copy[name]}<ExternalLinkIcon aria-hidden="true"/>
                </a>
              </li>)}
            </ul>
          </div>}
          {translated && <div className="mb-2 text-muted-foreground">{copy.translation}</div>}
          <DocumentPanel title={doc.label} text={localized} lang={translated ? locale : 'en'}/>
          {translated && <Accordion className="mt-1"><AccordionItem value="original">
            <AccordionTrigger>{copy.english}</AccordionTrigger>
            <AccordionContent><DocumentPanel title={copy.english} text={doc.english} lang="en"/></AccordionContent>
          </AccordionItem></Accordion>}
        </AccordionContent>
      </AccordionItem>;
        })}
  </Accordion>;
}
