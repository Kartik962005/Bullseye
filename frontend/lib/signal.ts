'use client';

import { useSyncExternalStore } from 'react';

// A value that changes many times a second (the price under a finger). Only the
// component that shows it re-renders.

export type Signal<T> = { get: () => T; set: (value: T) => void; subscribe: (changed: () => void) => () => void };

export function createSignal<T>(value: T): Signal<T> {
  const listeners = new Set<() => void>();
  return {
    get: () => value,
    set(next) {
      if (Object.is(next, value)) return;
      value = next;
      listeners.forEach(changed => changed());
    },
    subscribe(changed) {
      listeners.add(changed);
      return () => void listeners.delete(changed);
    },
  };
}

export const useSignal = <T,>(signal: Signal<T>) => useSyncExternalStore(signal.subscribe, signal.get, signal.get);
