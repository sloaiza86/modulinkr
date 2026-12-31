import { brandLogo } from "@/lib/brand";
import messages from "@/locales/messages.catalog.ts";
export function HeaderBrand({ dark }) {
    return <img src={brandLogo(dark)} alt={messages.login.brand} width={1471} height={256} className="h-14 w-auto max-w-40 object-contain object-left"/>;
}
