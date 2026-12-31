import { LoadingPanel } from '@/components/ui/workspace-loading';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeftIcon, ChevronRightIcon } from 'lucide-react';
import { Button } from "@/components/ui/button.tsx";
import { Separator } from "@/components/ui/separator.tsx";
import { cn } from "@/lib/utils.ts";
import { ReviewSearch } from "@/review/review-search.tsx";
import { useIsMobile } from "@/hooks/use-mobile";
import { Article } from "@/interface/access/help/article.jsx";
import { helpCopy } from "@/help/help-copy.ts";
import { chapterTarget, findTopics, readGuide } from "@/help/model.ts";
// Se incluyen las direcciones. El texto se descarga al abrir la guía en el idioma seleccionado.
const guides = import.meta.glob('../../../../../../../docs/help/{setup,manual}/*.md', {
    eager: true, import: 'default', query: '?url&no-inline',
});
export default function HelpReader(props) {
    const { book, locale } = props;
    const smallScreen = useIsMobile();
    const copy = helpCopy[locale];
    const [topics, setTopics] = useState();
    const [failed, setFailed] = useState(false);
    const [attempt, setAttempt] = useState(0);
    useEffect(() => {
        const controller = new AbortController();
        const { signal } = controller;
        async function load() {
            const url = guides['../../../../../../../docs/help/' + book + '/' + locale + '.md'];
            if (!url)
                throw new Error('help_source_missing');
            const response = await fetch(url, { signal, cache: attempt ? 'reload' : 'default' });
            if (!response.ok)
                throw new Error('help_load_failed');
            const text = await response.text();
            if (!signal.aborted)
                setTopics(readGuide(text));
        }
        void load().catch(() => { if (!signal.aborted)
            setFailed(true); });
        return () => controller.abort();
    }, [book, locale, attempt]);
    if (failed) return <div className="space-y-3 p-6 text-sm">
      <p role="alert">{copy.unavailable}</p>
      <Button variant="outline" type="button" onClick={() => { setFailed(false); setAttempt(attempt + 1); }}>{copy.retry}</Button>
    </div>;
    if (!topics) return <LoadingPanel label={copy.loading}/>;
    const topicId = props.book === 'setup' ? props.chapter + '.0' : props.topic;
    const initial = topics.find(topic => topic.id === topicId);
    return <Reader book={book} locale={locale} initial={initial} topics={topics} mobile={props.mobile ?? smallScreen}/>;
}
function Reader({ book, locale, initial, topics, mobile = false }) {
    const copy = helpCopy[locale];
    const compact = book === 'setup';
    const [query, setQuery] = useState('');
    const [selected, setSelected] = useState(() => compact ? initial : chapterTarget(topics, location.hash) ?? initial ?? (mobile ? undefined : topics[0]));
    const [result, setResult] = useState();
    const [reading, setReading] = useState(Boolean(selected));
    const [position, setPosition] = useState();
    const content = useRef(null);
    const index = useRef(null);
    const matches = useMemo(() => findTopics(topics, query), [topics, query]);
    const searching = Boolean(query.trim());
    const active = searching ? result ?? matches[0]?.item : selected;
    const showingIndex = !mobile || !reading;
    const indexOnly = !searching && !selected;
    useEffect(() => {
        if (!compact && !mobile && !searching) {
            index.current?.querySelector('[aria-current]')?.scrollIntoView({ block: 'nearest' });
        }
    }, [compact, mobile, searching, selected]);
    const label = searching ? copy.results : copy.index;
    const search = <ReviewSearch id={book + '-help-search'} label={copy.search} value={query} onValueChange={value => {
            setQuery(value);
            setResult(undefined);
            if (content.current)
                content.current.scrollTop = 0;
            if (index.current)
                index.current.scrollTop = 0;
        }}/>;
    const open = useCallback((topic, top = 0) => {
        setSelected(topic);
        setResult(topic);
        setReading(true);
        if (compact)
            setQuery('');
        setPosition({ top });
    }, [compact]);
    // Al volver, se sitúa el artículo antes de mostrar el primer fotograma.
    useLayoutEffect(() => {
        if (!position || !content.current)
            return;
        content.current.scrollTop = position.top;
        content.current.focus({ preventScroll: true });
    }, [position]);
    function followChapter(topic) {
        history.replaceState({ ...history.state, helpReturn: { id: active?.id, query, top: content.current?.scrollTop } }, '');
        history.pushState(null, '', '#chapter-' + topic.chapter);
        setQuery('');
        open(topic);
    }
    useEffect(() => {
        if (compact)
            return;
        function restore(event) {
            const params = new URLSearchParams(location.search);
            if (params.get('screen') !== 'help' && params.get('page') !== 'help')
                return;
            const previous = event.state?.helpReturn;
            const topic = topics.find(item => item.id === previous?.id) ?? chapterTarget(topics, location.hash);
            if (!topic)
                return;
            setQuery(previous?.query ?? '');
            open(topic, previous?.top);
        }
        window.addEventListener('popstate', restore);
        return () => window.removeEventListener('popstate', restore);
    }, [compact, open, topics]);
    function choose(topic) {
        if (!compact && (location.hash.startsWith('#chapter-') || history.state?.helpReturn)) {
            const url = new URL(location.href);
            url.hash = topic.parent ? '' : 'chapter-' + topic.chapter;
            history.replaceState(null, '', url);
        }
        open(topic);
    }
    const links = <nav aria-label={label} ref={index} className={cn('min-w-0 space-y-0.5', !compact && 'min-h-0 flex-1 overflow-y-auto px-3 pb-4')}>
    <p className="px-2.5 pb-1.5 text-sm font-medium text-muted-foreground" aria-live="polite">{label}</p>
    {!matches.length && <p role="status" className="px-2.5 text-sm text-muted-foreground">{copy.empty}</p>}
    {matches.map(({ item, snippet }) => {
            if (compact && !searching && item === active)
                return null;
            const current = !compact && (item === active || (!searching && item.chapter === active?.chapter));
            return <Button key={item.id} variant="ghost" type="button" onClick={() => choose(item)} aria-current={current ? 'page' : undefined} className={cn('h-auto min-h-9 w-full justify-start gap-2 whitespace-normal px-2.5 py-2 text-left font-normal max-md:min-h-11', current && 'bg-muted text-foreground')}>
        {!searching && !compact && <span className="chapter47" aria-hidden>{String(item.chapter).padStart(2, "0")}</span>}<span className="min-w-0 flex-1 space-y-1 wrap-anywhere">
          <span className={cn('block leading-snug', current && 'font-semibold')}>
            {item.parent && <span className="block text-xs font-normal text-muted-foreground">{item.parent}</span>}
            {compact || searching ? item.title : item.title.replace(/^\d+\.\s*/, '')}
          </span>
          {snippet && <span className="line-clamp-3 text-xs leading-normal text-muted-foreground">{snippet}</span>}
        </span>
        {(compact || searching) && <ChevronRightIcon data-icon="inline-end" className="shrink-0"/>}
      </Button>;
        })}
  </nav>;
    if (compact)
        return <>
    <div className="border-b px-5 pb-4">{search}</div>
    <div ref={content} tabIndex={-1} className="min-h-0 flex-1 space-y-5 overflow-y-auto overscroll-contain px-5 py-5 outline-none">
      {!searching && selected && <>
        <Article item={selected} topics={topics} locale={locale} mobile={mobile}/>
        <Separator />
      </>}
      {links}
    </div>
  </>;
    return <div className="flex h-full min-h-0 w-full min-w-0 flex-1 bg-background">
    {showingIndex && <aside className={cn('flex min-h-0 min-w-0 flex-col gap-5 pt-5 max-md:flex-1', indexOnly ? 'mx-auto w-full max-w-[72ch]' : 'md:w-64 md:max-w-[calc(100%_-_21rem)] md:shrink-0 md:border-r lg:w-80')}>
      <div className="px-5"><h1>{copy.manual}</h1>{search}</div>
      {links}
    </aside>}
    {(!mobile || reading) && active && <div ref={content} tabIndex={-1} className="@container/reader min-h-0 min-w-0 flex-1 overflow-y-auto overscroll-contain p-4 outline-none md:p-6 lg:p-9">
      {mobile && <Button variant="ghost" type="button" className="mb-4 -ms-2" onClick={() => {
                    setReading(false);
                    requestAnimationFrame(() => index.current?.querySelector('[aria-current]')?.focus());
                }}><ArrowLeftIcon data-icon="inline-start"/>{copy.back}</Button>}
      <Article item={active} topics={topics} locale={locale} mobile={mobile} onChapter={followChapter}/>
    </div>}
  </div>;
}
