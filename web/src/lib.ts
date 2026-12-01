import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...values: ClassValue[]) {
  return twMerge(clsx(values))
}

export function prettyDate(value: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
}

export function requestExample(endpoint: string) {
  const quote = (value: string) => "'" + value.replaceAll("'", "'\\''") + "'"
  return [
    'curl --fail-with-body ' + quote(endpoint) + ' \\',
    '  -H "Authorization: Bearer ${TELEMETRY_INGESTION_KEY}" \\',
    "  -H 'Content-Type: application/json' \\",
    "  --data @- <<JSON",
    '{',
    '  "events": [{',
    '    "event_id": "$(uuidgen)",',
    '    "event_name": "example.signal",',
    '    "timestamp": "$(date -u +%FT%TZ)",',
    '    "properties": { "value": 1 }',
    '  }]',
    '}',
    'JSON',
  ].join('\n')
}

export async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    const source = document.createElement('textarea')
    source.value = text
    source.style.position = 'fixed'
    source.style.opacity = '0'
    const previous = document.activeElement
    // Keep the selection inside a focused Radix dialog when applicable.
    const container = previous?.closest('[role="dialog"]') ?? document.body
    container.append(source)
    source.select()
    try {
      return document.execCommand('copy')
    } catch {
      return false
    } finally {
      source.remove()
      if (previous instanceof HTMLElement) previous.focus()
    }
  }
}
