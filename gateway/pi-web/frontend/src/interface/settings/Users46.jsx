import { useRef } from 'react';
import { UsersSettings } from "@/interface/controls/review/users-settings.jsx";
import { Card } from "@/components/ui/card.tsx";
import { EditorStatus46 } from "@/interface/settings/user-editor-state.js";
import { IdentityConnection, useLiveIdentity } from '@/review/identity-connection.tsx';
export function Users46({ onDirty }) {
    const client = useLiveIdentity(true);
    const navigation = useRef(null);
    return <Card className="users46">
  <EditorStatus46.Provider value={onDirty}>
   <IdentityConnection.Provider value={client}>
    <UsersSettings {...client.snapshot} active navigationRef={navigation}/>
   </IdentityConnection.Provider>
  </EditorStatus46.Provider>
 </Card>;
}
