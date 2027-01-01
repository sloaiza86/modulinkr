import { currentStyle, saveStylePreference, themePreference, setThemePreference, resolvedTheme } from '@/lib/appearance';
const scheme = matchMedia('(prefers-color-scheme: dark)');

export function attributes46(style) {
    return { 'data-demo-font': style.font, 'data-demo-accent': style.accent, 'data-demo-size': style.size, 'data-demo-density': style.density };
}
function applyStyle() {
    for (const [k, v] of Object.entries(attributes46(currentStyle())))
        document.documentElement.setAttribute(k, v);
}
export function storeStyle46(value) {
    if (!saveStylePreference(value)) return false;
    applyStyle();
    return true;
}
export const style46 = currentStyle;
export const mode46 = themePreference;
export const dark46 = () => resolvedTheme() === 'dark';
export function subscribe46(cb) {
    window.addEventListener('modulinkr:appearance', cb);
    window.addEventListener('storage', cb);
    return () => {
        window.removeEventListener('modulinkr:appearance', cb);
        window.removeEventListener('storage', cb);
    };
}
export function change46(value, origin) {
    if (!setThemePreference(value)) return false;
    if (origin) window.dispatchEvent(new CustomEvent('modulinkr:theme', { detail: origin }));
    return true;
}
function listen(active, update) {
    applyStyle();
    const sync = (e) => {
        if (e.type === 'storage') applyStyle();
        if (active !== dark46()) update(e.type === 'modulinkr:theme' ? e.detail : document.documentElement, dark46());
    };
    scheme.addEventListener('change', sync);
    window.addEventListener('modulinkr:theme', sync);
    window.addEventListener('storage', sync);
    return () => {
        scheme.removeEventListener('change', sync);
        window.removeEventListener('modulinkr:theme', sync);
        window.removeEventListener('storage', sync);
    };
}
window.appearance46 = { dark46, change46, listen };
