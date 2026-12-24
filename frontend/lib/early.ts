/**
 * What someone typed into a field before the page came alive. A page that reads
 * its address starts as a still copy, marked with data-still, and that copy is
 * thrown away a moment later: its text and the cursor move to the new field.
 */
export function typedEarly(id: string): { text: string; focus: boolean } | null {
  if (typeof document === 'undefined') return null;
  const field = document.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#${id}[data-still]`);
  if (!field) return null;
  return { text: field.value.replace(/\n+$/, ''), focus: field === document.activeElement };
}

export function takeCursor(field: HTMLInputElement | HTMLTextAreaElement | null) {
  if (!field) return;
  field.focus({ preventScroll: true });
  field.setSelectionRange(field.value.length, field.value.length);
}
