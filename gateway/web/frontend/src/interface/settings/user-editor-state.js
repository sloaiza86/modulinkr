import { createContext, useContext, useLayoutEffect } from 'react';
export const EditorStatus46 = createContext(null);
export function useUsersDirty46(dirty) {
    const mark = useContext(EditorStatus46);
    useLayoutEffect(() => { mark?.(dirty); return () => mark?.(false); }, [mark, dirty]);
}
