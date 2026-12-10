"use client"

import { useEffect, useRef, useState, useSyncExternalStore } from "react"
import { createPortal } from "react-dom"
import {
  AnimatePresence,
  motion,
  useMotionValue,
  type HTMLMotionProps,
} from "motion/react"

import { cn } from "@/lib/utils"

const CLICKABLE_SELECTOR = [
  "a[href]",
  "button:not(:disabled)",
  "[role='button']:not([aria-disabled='true'])",
  "[role='link']",
  "[role='menuitem']:not([aria-disabled='true'])",
  "[role='tab']:not([aria-disabled='true'])",
  "[role='checkbox']:not([aria-disabled='true'])",
  "[role='radio']:not([aria-disabled='true'])",
  "[role='switch']:not([aria-disabled='true'])",
  "[role='option']:not([aria-disabled='true'])",
  "summary",
  "select:not(:disabled)",
  "input[type='checkbox']:not(:disabled)",
  "input[type='radio']:not(:disabled)",
  "input[type='submit']:not(:disabled)",
  "input[type='button']:not(:disabled)",
  "input[type='file']:not(:disabled)",
  "label[for]",
  "[data-clickable='true']",
  ".cursor-pointer",
].join(",")

function isClickableTarget(target: EventTarget | null): boolean {
  if (!(target instanceof Element)) return false
  const clickable = target.closest(CLICKABLE_SELECTOR)
  if (!clickable) return false
  const disabled = target.closest(":disabled, [aria-disabled='true'], .cursor-not-allowed")
  if (disabled && clickable.contains(disabled)) return false
  return true
}

/**
 * A custom pointer component that displays an animated cursor.
 * Add this as a child to any component to enable a custom pointer when hovering.
 * You can pass custom children to render as the pointer.
 *
 * @component
 * @param {HTMLMotionProps<"div">} props - The component props
 */
export function Pointer({
  className,
  style,
  children,
  ...props
}: HTMLMotionProps<"div">): React.ReactNode {
  const x = useMotionValue(0)
  const y = useMotionValue(0)
  const [isActive, setIsActive] = useState<boolean>(false)
  const [isClickable, setIsClickable] = useState<boolean>(false)
  const isClient = useSyncExternalStore(
    () => () => { },
    () => true,
    () => false
  )
  const containerRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const parentElement =
      typeof window !== "undefined"
        ? (containerRef.current?.parentElement ?? null)
        : null

    const updateClickable = (target: EventTarget | null) => {
      const next = isClickableTarget(target)
      setIsClickable((prev) => (prev === next ? prev : next))
    }

    const handlePointerMove = (e: PointerEvent) => {
      if (e.pointerType === "touch") return
      x.set(e.clientX)
      y.set(e.clientY)
      setIsActive(true)
      updateClickable(e.target)
    }

    const handlePointerEnter = (e: PointerEvent) => {
      if (e.pointerType === "touch") return
      x.set(e.clientX)
      y.set(e.clientY)
      setIsActive(true)
      updateClickable(e.target)
    }

    const handlePointerLeave = (e: PointerEvent) => {
      if (e.pointerType === "touch") return
      setIsActive(false)
      setIsClickable(false)
    }

    if (parentElement) {
      parentElement.style.cursor = "none"
      parentElement.dataset.customPointer = "true"
      parentElement.addEventListener("pointermove", handlePointerMove)
      parentElement.addEventListener("pointerenter", handlePointerEnter)
      parentElement.addEventListener("pointerleave", handlePointerLeave)
    }

    return () => {
      if (parentElement) {
        parentElement.style.cursor = ""
        delete parentElement.dataset.customPointer
        parentElement.removeEventListener("pointermove", handlePointerMove)
        parentElement.removeEventListener("pointerenter", handlePointerEnter)
        parentElement.removeEventListener("pointerleave", handlePointerLeave)
      }
    }
  }, [x, y])

  const pointerOverlay = (
    <AnimatePresence>
      {isActive && (
        <motion.div
          className={cn(
            "pointer-events-none fixed z-[99999]",
            isClickable
              ? "transform-[translate(-38%,-10%)]"
              : "transform-[translate(-50%,-50%)]"
          )}
          style={{
            top: y,
            left: x,
            ...style,
          }}
          initial={{
            scale: 0,
            opacity: 0,
          }}
          animate={{
            scale: isClickable ? 1.08 : 1,
            opacity: 1,
          }}
          exit={{
            scale: 0,
            opacity: 0,
          }}
          transition={{ duration: 0.12 }}
          {...props}
        >
          {children ||
            (isClickable ? (
              <svg
                stroke="currentColor"
                fill="currentColor"
                strokeWidth="1.4"
                strokeLinecap="round"
                strokeLinejoin="round"
                viewBox="0 0 24 24"
                height="26"
                width="26"
                xmlns="http://www.w3.org/2000/svg"
                className={cn(
                  "stroke-white text-black drop-shadow-[0_0_8px_rgba(34,197,94,0.55)]",
                  className
                )}
              >
                <path d="M8 12.5V4a1.5 1.5 0 0 1 3 0v6a1.5 1.5 0 0 1 3 0v.5a1.5 1.5 0 0 1 3 0v1a1.5 1.5 0 0 1 3 0v4A5.5 5.5 0 0 1 14.5 21H11a4.5 4.5 0 0 1-3.6-1.8l-3-4a1.4 1.4 0 0 1 2.2-1.7L8 15V12.5Z" />
              </svg>
            ) : (
              <svg
                stroke="currentColor"
                fill="currentColor"
                strokeWidth="1"
                viewBox="0 0 16 16"
                height="24"
                width="24"
                xmlns="http://www.w3.org/2000/svg"
                className={cn(
                  "rotate-[-70deg] stroke-white text-black drop-shadow-[0_0_6px_rgba(34,197,94,0.4)]",
                  className
                )}
              >
                <path d="M14.082 2.182a.5.5 0 0 1 .103.557L8.528 15.467a.5.5 0 0 1-.917-.007L5.57 10.694.803 8.652a.5.5 0 0 1-.006-.916l12.728-5.657a.5.5 0 0 1 .556.103z" />
              </svg>
            ))}
        </motion.div>
      )}
    </AnimatePresence>
  )

  return (
    <>
      <div ref={containerRef} />
      {isClient ? createPortal(pointerOverlay, document.body) : null}
    </>
  )
}
