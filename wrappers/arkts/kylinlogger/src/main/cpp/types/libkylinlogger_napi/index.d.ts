// Type declarations for libkylinlogger_napi.so (the NAPI bridge).
//
// One declaration per exported native function. Handles are NAPI externals,
// which ArkTS sees as plain objects: opaque, never constructed by the caller.

export const version: () => string;
export const propagationHeader: () => string;
export const create: (optionsJson: string | null) => Object | null;
export const destroy: (handle: Object) => void;
export const log: (handle: Object, level: string, component: string, message: string,
                  fieldsJson: string | null) => number;
export const child: (handle: Object, component: string) => Object | null;
export const setLevel: (handle: Object, level: string) => number;
export const flush: (handle: Object) => number;
export const queueDropped: (handle: Object) => number;
export const tracePush: (traceId: string, spanId: string | null) => number;
export const tracePop: () => number;
export const lastErrorMessage: () => string | null;
