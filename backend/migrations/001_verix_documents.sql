create table public.verix_documents (
  id text primary key check (id ~ '^[0-9a-f]{32}$'),
  filename text not null,
  created_at timestamptz not null default now(),
  result jsonb not null,
  verified int not null,
  recovered int not null,
  needs_review int not null
);
create index verix_documents_created_at_idx on public.verix_documents (created_at desc);
alter table public.verix_documents enable row level security;
revoke all on public.verix_documents from anon, authenticated;
