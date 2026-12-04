CREATE SCHEMA "app";
--> statement-breakpoint
CREATE TABLE "app"."shortlist" (
	"id" text PRIMARY KEY NOT NULL,
	"user_id" text NOT NULL,
	"name" text NOT NULL,
	"created_at" timestamp with time zone DEFAULT now() NOT NULL,
	"updated_at" timestamp with time zone DEFAULT now() NOT NULL,
	CONSTRAINT "shortlist_name_length" CHECK (char_length("app"."shortlist"."name") between 1 and 80 and "app"."shortlist"."name" = btrim("app"."shortlist"."name"))
);
--> statement-breakpoint
CREATE TABLE "app"."shortlist_player" (
	"id" text PRIMARY KEY NOT NULL,
	"shortlist_id" text NOT NULL,
	"player_id" integer NOT NULL,
	"note" text DEFAULT '' NOT NULL,
	"club_slug" text,
	"slot" text,
	"snapshot" jsonb,
	"added_at" timestamp with time zone DEFAULT now() NOT NULL,
	"note_updated_at" timestamp with time zone,
	CONSTRAINT "shortlist_player_unique" UNIQUE("shortlist_id","player_id"),
	CONSTRAINT "shortlist_player_note_length" CHECK (char_length("app"."shortlist_player"."note") <= 2000),
	CONSTRAINT "shortlist_player_id_positive" CHECK ("app"."shortlist_player"."player_id" > 0),
	CONSTRAINT "shortlist_player_need_complete" CHECK (("app"."shortlist_player"."club_slug" is null) = ("app"."shortlist_player"."slot" is null) and ("app"."shortlist_player"."slot" is null) = ("app"."shortlist_player"."snapshot" is null))
);
--> statement-breakpoint
ALTER TABLE "app"."shortlist" ADD CONSTRAINT "shortlist_user_id_user_id_fk" FOREIGN KEY ("user_id") REFERENCES "auth"."user"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
ALTER TABLE "app"."shortlist_player" ADD CONSTRAINT "shortlist_player_shortlist_id_shortlist_id_fk" FOREIGN KEY ("shortlist_id") REFERENCES "app"."shortlist"("id") ON DELETE cascade ON UPDATE no action;--> statement-breakpoint
CREATE UNIQUE INDEX "shortlist_user_name_unique" ON "app"."shortlist" USING btree ("user_id",lower("name"));