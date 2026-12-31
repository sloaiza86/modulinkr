// Adaptación del componente Vibra UI al idioma y estados de ModuLinkr.
import copy from "./progress-copy.catalog.ts"
import * as React from "react"

import { cn } from "@/lib/utils"


export type StageState = "done" | "active" | "pending" | "blocked"

export type StageProgressStage = {
  id: string
  label: string
  state: StageState
}
const STATE_LABELS: Record<StageState, string> = {
  done: copy.done,
  active: copy.active,
  pending: copy.pending,
  blocked: copy.blocked,
}
const SEGMENT_TRACK: Record<StageState, string> = {
  done: "bg-primary",
  active: "bg-muted",
  pending: "bg-muted",
  blocked: "bg-destructive",
}

const SEGMENT_HEIGHT = { default: "h-1.5", sm: "h-1" } as const

export type StageProgressProps = React.ComponentProps<"div"> & {
  stages: StageProgressStage[]
  size?: "sm" | "default"
}


function StageProgress({
  className,
  stages,
  size = "default",
  ...props
}: StageProgressProps) {
  const done = stages.filter((stage) => stage.state === "done").length
  const current =
    stages.find((stage) => stage.state === "active") ??
    stages.find((stage) => stage.state === "blocked")
  const reached = Math.min(done + (current ? 1 : 0), stages.length)

  const summary = current
    ? `${reached} ${copy.of} ${stages.length}: ${current.label}`
    : `${reached} ${copy.of} ${stages.length}`

  return (
    <div
      data-slot="stage-progress"
      data-size={size}
      className={cn("w-full", className)}
      {...props}
    >
      <ol
        aria-label={summary}
        className={cn("flex w-full items-start", size === "sm" ? "gap-1" : "gap-1.5")}
      >
        {stages.map((stage) => (
          <li
            key={stage.id}
            data-slot="stage-progress-segment"
            data-state={stage.state}
            className="flex min-w-0 flex-1 flex-col gap-1"
          >
            <span
              className={cn(
                "relative w-full overflow-hidden rounded-full",
                SEGMENT_HEIGHT[size],
                SEGMENT_TRACK[stage.state]
              )}
            >
              {stage.state === "active" ? (
                <span
                  data-slot="stage-progress-fill"
                  aria-hidden="true"
                  className="absolute inset-y-0 start-0 w-1/2 animate-pulse rounded-full bg-primary [animation-duration:calc(var(--duration-slow,320ms)*4)] motion-reduce:animate-none in-data-[motion=reduced]:animate-none"
                />
              ) : null}
            </span>

            <span
              className={cn(
                "break-words font-medium",
                size === "sm" ? "text-xs" : "text-xs",
                stage.state === "pending" ? "text-muted-foreground" : "text-foreground"
              )}
            >
              {stage.label}
            </span>
            <span className="sr-only">{STATE_LABELS[stage.state]}</span>
          </li>
        ))}
      </ol>
    </div>
  )
}

export { StageProgress }

