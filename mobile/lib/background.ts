// What happens when the app leaves the screen, without React. Any state other than "active" covers the content (the app switcher
// snapshot is taken while the app is "inactive" on iOS and "background" on Android). Time away is counted from leaving "active". After
// DROP_AFTER_MS away the data in memory is dropped: by a timer if the platform runs JavaScript timers in the background (it may not),
// and in any case on return, before the screen is uncovered for new data; the return then loads again.

export const DROP_AFTER_MS = 5 * 60 * 1000;

export type Timers = { set: (fn: () => void, ms: number) => unknown; clear: (handle: unknown) => void };
export type GuardActions = { cover: (on: boolean) => void; drop: () => void; reload: () => void };

export class BackgroundGuard {
  #since: number | null = null;
  #timer: unknown = null;
  #dropped = false;
  #live = true;

  readonly now: () => number;
  readonly timers: Timers;
  readonly actions: GuardActions;

  constructor(now: () => number, timers: Timers, actions: GuardActions) {
    this.now = now;
    this.timers = timers;
    this.actions = actions;
  }

  #clearTimer(): void {
    if (this.#timer !== null) this.timers.clear(this.#timer);
    this.#timer = null;
  }

  #drop(): void {
    if (this.#dropped) return;
    this.#dropped = true;
    this.actions.drop();
  }

  onAppState(state: string): void {
    if (!this.#live) return;
    if (state !== "active") {
      this.actions.cover(true);
      if (this.#since === null) {
        this.#since = this.now();
        this.#dropped = false;
        this.#timer = this.timers.set(() => {
          this.#timer = null;
          this.#drop();
        }, DROP_AFTER_MS);
      }
      return;
    }
    this.#clearTimer();
    if (this.#since !== null && this.now() - this.#since >= DROP_AFTER_MS) this.#drop();   // before the cover is lifted
    this.actions.cover(false);
    if (this.#dropped) this.actions.reload();
    this.#since = null;
    this.#dropped = false;
  }

  dispose(): void {
    this.#live = false;
    this.#clearTimer();
  }
}
