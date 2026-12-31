import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { Alert } from "@/components/ui/alert";
import { Fragment, useId, useState } from 'react';
import { ExpandIcon, XIcon, ZoomInIcon, ZoomOutIcon } from 'lucide-react';
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { CodeBlock, CodeBlockContent } from "@/interface/access/components/ui/code-block.jsx";
import { cn } from "@/lib/utils.ts";
import { helpCopy } from "@/help/help-copy.ts";
import { chapterTarget, inlineParts, linkPattern, manualImageSize, mediaPath, readingGroups } from "@/help/model.ts";
const sources = import.meta.glob([
    '../../../../../../../docs/help/figures/{setup,manual}/*.svg',
    '../../../../../../../docs/help/screens/*/{manual,setup}-*.png',
], { eager: true, import: 'default', query: '?url&no-inline' });
const screenLinks = {
    'manual-overview': '/?screen=overview',
};
function Reference({ href, links, children, image }) {
    if (!links)
        return children;
    const style = cn('rounded-xs underline underline-offset-3 decoration-muted-foreground/60 hover:decoration-current focus-visible:ring-2 focus-visible:ring-ring', image && 'block');
    const chapter = chapterTarget(links.topics, href);
    if (chapter)
        return <a href={href} className={style} onClick={event => {
                if (event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey)
                    return;
                event.preventDefault();
                links.onChapter(chapter);
            }}>{children}</a>;
    if (!/^(?:\/\?screen=|\/recover-server$|https:\/\/)/.test(href))
        return children;
    return <a href={href} target="_blank" rel="noopener noreferrer" aria-description={helpCopy[links.locale].newTab} className={style}>{children}</a>;
}
function inline(text, links) {
    return text.split(inlineParts).map((part, i) => {
        const link = linkPattern.exec(part);
        if (link) {
            const label = link[1].replace(/^\*\*(.+)\*\*$/, '$1');
            return <Reference key={i} href={link[2]} links={links}>
        {label !== link[1] ? <strong className="font-semibold">{label}</strong> : label}
      </Reference>;
        }
        if (part.startsWith('**'))
            return <strong key={i} className="font-semibold">{part.slice(2, -2)}</strong>;
        if (part.startsWith('`'))
            return <code key={i} className="font-mono text-[0.94em]">{part.slice(1, -1)}</code>;
        return part;
    });
}
function Illustration({ media, locale, links, mobile }) {
    const screen = media.kind === 'screen';
    const href = links && screen && screenLinks[media.id];
    const copy = helpCopy[locale];
    const caption = useId();
    const [zoom, setZoom] = useState(false);
    const src = sources['../../../../../../../docs/help/' + mediaPath(media, locale, mobile)];
    const size = manualImageSize(media.id, locale, mobile);
    const image = <img className={cn('mx-auto h-auto w-full rounded-md border bg-white object-contain', !screen && (links ? 'max-h-[36rem] p-3' : 'max-h-96 p-3'))} {...size} src={src} alt={media.alt || media.caption} loading="lazy" decoding="async"/>;
    return <figure className="relative my-1 space-y-2">
      {href ? <Reference href={href} links={links} image>{image}</Reference> : image}
      <figcaption className="flex items-center justify-between gap-2 text-sm leading-relaxed text-muted-foreground">
        <span id={caption}>{media.caption}</span>
        <Dialog onOpenChange={open => { if (open) setZoom(mobile); }}>
          <DialogTrigger aria-label={copy.enlarge} aria-describedby={caption} title={copy.enlarge}
            render={<Button variant="outline" size="icon-lg" className={cn("max-md:size-11", !href && "after:absolute after:inset-0 after:cursor-zoom-in")}/>}>
            <ExpandIcon aria-hidden/>
          </DialogTrigger>
          <DialogContent lang={locale} aria-describedby={undefined} showCloseButton={false} renderNestedOverlay
            overlayClassName="motion-reduce:animate-none"
            className="h-[94dvh] motion-reduce:animate-none grid-rows-[auto_minmax(0,1fr)] gap-2 p-3 sm:max-w-[min(94vw,90rem)]">
            <div className="flex min-w-0 items-center gap-2">
              <DialogTitle className="min-w-0 flex-1 text-sm leading-snug wrap-anywhere">{media.caption}</DialogTitle>
              <Button variant="ghost" size="icon-lg" className="max-md:size-11" type="button"
                title={zoom ? copy.fitWidth : copy.zoomIn} aria-label={zoom ? copy.fitWidth : copy.zoomIn}
                onClick={() => setZoom(value => !value)}>
                {zoom ? <ZoomOutIcon aria-hidden/> : <ZoomInIcon aria-hidden/>}
              </Button>
              <DialogClose aria-label={copy.close} render={<Button variant="ghost" size="icon-lg" className="max-md:size-11"/>}>
                <XIcon aria-hidden/>
              </DialogClose>
            </div>
            <div tabIndex={0} role="region" aria-label={media.caption}
              className="flex min-h-0 min-w-0 overflow-auto overscroll-contain rounded-md bg-white focus-visible:ring-2 focus-visible:ring-ring">
              <img src={src} alt={media.alt || media.caption} {...size} className={cn("m-auto h-auto max-w-none shrink-0", zoom ? "w-[200%]" : "w-full")}/>
            </div>
          </DialogContent>
        </Dialog>
      </figcaption>
    </figure>;
}
function Content({ topic, locale, links, mobile, following }) {
    const format = (text) => inline(text, links);
    function renderBlock(block, i) {
        if (block.kind === 'paragraph')
            return <p key={i}>{format(block.text)}</p>;
        if (block.kind === 'note')
            return <Alert key={i} role="note" className="block whitespace-pre-line leading-relaxed">{format(block.text)}</Alert>;
        if (block.kind === 'table')
            return <Table key={i} className="table-fixed">
              <TableHeader><TableRow>{block.headers.map((value, col) =>
                <TableHead key={col} scope="col" className="h-auto whitespace-normal py-2 align-top wrap-anywhere">{format(value)}</TableHead>
              )}</TableRow></TableHeader>
              <TableBody>{block.rows.map((row, id) => <TableRow key={id}>{row.map((value, col) =>
                <TableCell key={col} className="whitespace-normal align-top wrap-anywhere">{format(value)}</TableCell>
              )}</TableRow>)}</TableBody>
            </Table>;
        if (block.kind === 'command')
            return <CodeBlock key={i}><CodeBlockContent wrap>{block.text}</CodeBlockContent></CodeBlock>;
        if ('steps' in block) {
            const Tag = block.kind === 'ordered' ? 'ol' : 'ul';
            return <Tag key={i} start={Tag === 'ol' ? block.start : undefined} className={cn('space-y-3 ps-5 marker:font-medium', Tag === 'ol' ? 'list-decimal' : 'list-disc')}>
        {block.steps.map((step, index) => <li key={index} className="ps-1">
          {format(step.text)}
          {step.children.length > 0 && <ul className="my-2 list-disc space-y-2 ps-5">
            {step.children.map((line, j) => <li key={j}>{format(line)}</li>)}
          </ul>}
          {step.after && <p>{format(step.after)}</p>}
        </li>)}
      </Tag>;
        }
        return <Illustration key={i} media={block} locale={locale} links={links} mobile={mobile}/>;
    }
    if (!links)
        return topic.blocks.map(renderBlock);
    return readingGroups(topic.blocks).map(({ body, media, after }, i, groups) => {
        const next = i === groups.length - 1 ? following : undefined;
        const hasTail = after.length > 0 || Boolean(next?.length);
        return <div key={i} className="grid min-w-0 gap-4">
      <div className="min-w-0 space-y-4">{body.map(renderBlock)}</div>
      {media.length > 0 && <div className="grid min-w-0 content-start items-start gap-4">
        {media.map(renderBlock)}
      </div>}
      {hasTail && <div className="min-w-0 space-y-4">
        {after.map(renderBlock)}
        {next?.map(section => <section key={section.id} className="space-y-4 pt-3">
          <h3 className="text-xl font-semibold leading-snug">{section.title}</h3>
          {section.blocks.map(renderBlock)}
        </section>)}
      </div>}
    </div>;
    });
}
export function Article({ item, topics, locale, mobile, onChapter }) {
    const links = onChapter ? { locale, topics, onChapter } : null;
    const compact = !links;
    const sections = item.parent ? [] : topics.filter(topic => topic.chapter === item.chapter && topic.parent);
    const parts = [item, ...sections];
    const lastIllustrated = compact ? -1 : parts.findLastIndex(topic => topic.blocks.some(block => block.kind === 'screen' || block.kind === 'figure'));
    // Los apartados finales sin imágenes pueden continuar debajo del texto del último paso.
    const split = lastIllustrated < 0 ? parts.length : lastIllustrated + 1;
    return <article lang={locale} className={cn('min-w-0 select-text space-y-4 leading-relaxed wrap-anywhere', compact ? 'max-w-[72ch] text-sm' : 'mx-auto w-full text-base')}>
    <div className="space-y-2">
      {item.parent && <p className="text-sm text-muted-foreground">{item.parent}</p>}
      <h2 className={cn('font-semibold leading-tight tracking-tight', compact ? 'text-lg' : 'text-2xl')}>{item.title}</h2>
    </div>
    {parts.slice(0, split).map((topic, i) => <Fragment key={topic.id}>
      {i > 0 && <h3 className={cn('pt-3 font-semibold leading-snug', compact ? 'text-base' : 'text-xl')}>{topic.title}</h3>}
      <Content topic={topic} locale={locale} links={links} mobile={mobile} following={i === lastIllustrated ? parts.slice(split) : undefined}/>
    </Fragment>)}
  </article>;
}
