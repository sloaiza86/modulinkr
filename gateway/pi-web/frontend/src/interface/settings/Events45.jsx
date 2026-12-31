import { Alarms } from "@/interface/settings/events45Editor.jsx";
import { Quarantine45 } from "@/interface/settings/events45Quarantine.jsx";
export function Events45(props) { return props.kind === 'alarms' ? <Alarms {...props}/> : <Quarantine45 {...props}/>; }
