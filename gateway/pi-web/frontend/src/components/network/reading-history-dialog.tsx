import { Component, type ReactNode } from 'react'
import { ReadingHistoryState } from '@/components/network/reading-history-state'

export class HistoryBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed ? <ReadingHistoryState state="error" /> : this.props.children
  }
}
