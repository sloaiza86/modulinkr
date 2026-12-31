import { Button as ButtonPrimitive } from "@base-ui/react/button"
import type { VariantProps } from "class-variance-authority"
import { cn } from "cn"
import { Spinner } from "./spinner"
import { buttonVariants } from "./button-variants"

function Button({
  className,
  variant = "default",
  size = "default",
  busy = false,
  children,
  ...props
}: ButtonPrimitive.Props & VariantProps<typeof buttonVariants> & { busy?: boolean }) {
  const action = (size == null || size === "default" || size === "sm") &&
    (variant == null || ["default", "secondary", "outline", "destructive"].includes(variant))
  return (
    <ButtonPrimitive
      data-slot="button"
      data-mobile-action={action ? variant ?? "default" : undefined}
      className={cn(buttonVariants({ variant, size }), action && variant === "outline" && "max-md:relative", busy && "relative", className)}
      {...props}
      disabled={busy || props.disabled}
      aria-busy={busy || props["aria-busy"]}
    >
      {busy ? <>
        <span className="inline-flex items-center gap-[inherit] opacity-0">{children}</span>
        <Spinner className="absolute" aria-hidden="true" />
      </> : children}
    </ButtonPrimitive>
  )
}

export { Button }
