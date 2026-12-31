import { DestroyRef, ElementRef, afterNextRender, inject } from '@angular/core';

/**
 * Does something once, when the component has nearly been scrolled to: for what is too
 * large to fetch for a page nobody may read to the end. Called in its constructor.
 */
export function whenNear(then: () => void): void {
  const host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  const destroyed = inject(DestroyRef);
  afterNextRender(() => {
    if (typeof IntersectionObserver === 'undefined') return then();
    const watch = new IntersectionObserver(
      (seen) => {
        if (!seen.some((s) => s.isIntersecting)) return;
        watch.disconnect();
        then();
      },
      { rootMargin: '600px' },
    );
    watch.observe(host);
    destroyed.onDestroy(() => watch.disconnect());
  });
}
