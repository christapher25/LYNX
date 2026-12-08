// The app's secure store: expo-secure-store, readable only while the device is unlocked and never copied to another device or a
// backup. App-only (it loads a native module); the tests use a fake with the same three methods.
import * as SecureStore from "expo-secure-store";

import type { SecureStoreLike } from "./session.ts";

const OPTIONS: SecureStore.SecureStoreOptions = Object.freeze({ keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY });

export const deviceStore: SecureStoreLike = Object.freeze({
  getItemAsync: (key: string) => SecureStore.getItemAsync(key, OPTIONS),
  setItemAsync: (key: string, value: string) => SecureStore.setItemAsync(key, value, OPTIONS),
  deleteItemAsync: (key: string) => SecureStore.deleteItemAsync(key, OPTIONS),
});
