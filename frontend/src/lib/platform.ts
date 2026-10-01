/** Keyboard-shortcut label for the platform's primary modifier. */
export const isApplePlatform =
  typeof navigator !== 'undefined' && /Mac|iPhone|iPad/i.test(navigator.userAgent);

export const modKeyLabel = isApplePlatform ? '⌘' : 'Ctrl';
