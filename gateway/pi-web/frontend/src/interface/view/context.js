import * as React from 'react'
import * as ReactDOMModule from 'react-dom'
const domRenderer = ReactDOMModule
const NoticeContext = React.createContext(false)
const CurrentNodeContext = React.createContext(null)
const useCurrentNode = () => React.useContext(CurrentNodeContext)
function useTooltipContext() {
  return React.useContext(TrendContext)
}
const TrendContext = React.createContext(void 0)
function useSmallViewport() {
  let [e, t] = React.useState(() => typeof window !== 'undefined' && window.innerWidth < 768)
  React.useEffect(() => {
    let e = window.matchMedia(`(max-width: 767px)`)
    let n = (e) => {
      t(e.matches)
    }
    e.addEventListener(`change`, n)
    return () => e.removeEventListener(`change`, n)
  }, [])
  return e
}
const WorkspaceContext = React.createContext(null)
export {
  CurrentNodeContext,
  domRenderer,
  WorkspaceContext,
  NoticeContext,
  useCurrentNode,
  useSmallViewport,
  useTooltipContext,
}
