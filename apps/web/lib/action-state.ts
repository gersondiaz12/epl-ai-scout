/** What a form's server action returns, for useActionState. */
export type ActionState = { status: "idle" | "ok" | "error"; message: string };

export const IDLE: ActionState = { status: "idle", message: "" };
