import { Badge } from "@/components/ui/badge.tsx";
import copy from "@/review/firmware-campaign-copy.catalog";
const labels = copy.states;
function statusTone(state) {
    switch (state) {
        case 'completed':
        case 'confirmed':
        case 'verified':
            return 'success';
        case 'paused':
        case 'expired':
        case 'identity_blocked':
        case 'transport_pending':
        case 'image_unavailable':
        case 'waiting_connection':
            return 'warning';
        case 'failed':
            return 'destructive';
        default:
            return 'secondary';
    }
}
export function CampaignStatus({ state }) {
    return <Badge wrap variant={statusTone(state)}>{labels[state] ?? copy.unknown}</Badge>;
}
