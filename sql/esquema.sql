-- Índice del corpus: normas y sus fragmentos, con tsvector y embedding de bge-m3.
-- Se puede correr de nuevo sin error: `indexar` lo aplica en cada corrida y solo crea lo que falta.
create extension if not exists vector;
create extension if not exists unaccent;

-- create text search configuration no acepta if not exists.
do $$
begin
  if not exists (
    select from pg_ts_config where cfgname = 'es_unaccent' and pg_ts_config_is_visible(oid)
  ) then
    create text search configuration es_unaccent (copy = spanish);
    alter text search configuration es_unaccent
      alter mapping for hword, hword_part, word with unaccent, spanish_stem;
  end if;
end
$$;

create table if not exists documentos (
  id          serial primary key,
  tipo        text not null check (tipo in ('NCG', 'CIR', 'OFC')),
  numero      int  not null,
  anio        int  not null,
  titulo      text not null,
  url         text not null,
  sha256      char(64) not null unique,
  paginas     int  not null,
  cobertura   numeric(4, 3),          -- de la auditoría de pdf2md
  cargado_en  timestamptz not null default now(),
  unique (tipo, numero, anio)
);

create table if not exists fragmentos (
  id            bigserial primary key,
  documento_id  int  not null references documentos on delete cascade,
  orden         int  not null,
  seccion       text,
  pagina        int  not null,
  texto         text not null,
  tsv           tsvector generated always as
                  (to_tsvector('es_unaccent', coalesce(seccion, '') || ' ' || texto)) stored,
  embedding     vector(1024) not null,
  unique (documento_id, orden)
);

create index if not exists fragmentos_embedding_idx
  on fragmentos using hnsw (embedding vector_cosine_ops);
create index if not exists fragmentos_tsv_idx on fragmentos using gin (tsv);
