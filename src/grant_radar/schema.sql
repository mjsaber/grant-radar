create table if not exists raw_records (
    id integer primary key autoincrement,
    source_system text not null,
    source_record_id text not null,
    official_url text not null,
    fetched_at text not null,
    retrieval_query text not null,
    raw_payload_path text not null,
    parsed_fields_hash text,
    parser_version text,
    source_status text not null check(source_status in ('fetched', 'parsed', 'partial', 'parse_error')),
    content_sha256 text not null,
    created_at text not null default current_timestamp,
    unique(source_system, source_record_id, fetched_at)
);

create table if not exists research_profiles (
    profile_id text primary key,
    generated_at text not null,
    wiki_commit text not null,
    generator_version text not null,
    topic_terms_json text not null,
    query_families_json text not null,
    source_refs_json text not null,
    embedding_refs_json text not null,
    academic_track_json text not null,
    startup_track_json text not null,
    eligibility_refs_json text not null,
    negative_filters_json text not null,
    unique(wiki_commit, generator_version)
);

create table if not exists historical_awards (
    id integer primary key autoincrement,
    raw_record_id integer not null references raw_records(id) on delete restrict,
    source_system text not null,
    source_record_id text not null,
    official_url text not null,
    title text not null,
    abstract text,
    agency text,
    institute_or_division text,
    program text,
    mechanism_or_award_type text,
    opportunity_number text,
    study_section text,
    program_officers_json text,
    pi_names_json text,
    awardee text,
    start_date text,
    end_date text,
    fiscal_year integer,
    amount real,
    parsed_fields_hash text not null,
    parser_version text not null,
    parse_status text not null check(parse_status in ('parsed', 'partial', 'parse_error')),
    parse_notes text,
    is_current integer not null default 1 check(is_current in (0, 1)),
    superseded_at text,
    unique(source_system, source_record_id, parsed_fields_hash, parser_version)
);

create unique index if not exists one_current_historical_award
on historical_awards(source_system, source_record_id)
where is_current = 1;

create table if not exists funding_paths (
    path_id text primary key,
    query_family text not null,
    agency text,
    institute_or_division text,
    program text,
    mechanism text,
    opportunity_numbers_json text not null,
    study_sections_json text not null,
    program_officers_json text not null,
    keywords_json text not null,
    supporting_award_ids_json text not null,
    precedent_strength_score real not null,
    path_miner_version text not null,
    generated_at text not null
);

create table if not exists score_weight_versions (
    version_id text primary key,
    scientific_fit_weight real not null,
    historical_precedent_weight real not null,
    eligibility_mechanism_weight real not null,
    strategic_value_weight real not null,
    deadline_effort_weight real not null,
    created_at text not null default current_timestamp,
    is_active integer not null default 0 check(is_active in (0, 1)),
    check(
        abs(
            scientific_fit_weight
            + historical_precedent_weight
            + eligibility_mechanism_weight
            + strategic_value_weight
            + deadline_effort_weight
            - 1.0
        ) < 0.000001
    )
);

create unique index if not exists one_active_score_weight_version
on score_weight_versions(is_active)
where is_active = 1;

create table if not exists live_opportunities (
    id integer primary key autoincrement,
    raw_record_id integer not null references raw_records(id) on delete restrict,
    source_system text not null,
    source_record_id text not null,
    official_url text not null,
    title text not null,
    synopsis text,
    agency text,
    mechanism text,
    applicant_types_json text,
    eligibility_text text,
    posted_date text,
    close_date text,
    status text not null,
    parsed_fields_hash text not null,
    parser_version text not null,
    parse_status text not null check(parse_status in ('parsed', 'partial', 'parse_error')),
    parse_notes text,
    is_current integer not null default 1 check(is_current in (0, 1)),
    superseded_at text,
    unique(source_system, source_record_id, parsed_fields_hash, parser_version)
);

create unique index if not exists one_current_live_opportunity
on live_opportunities(source_system, source_record_id)
where is_current = 1;

create table if not exists opportunity_groups (
    group_id text primary key,
    canonical_key text not null unique,
    canonical_opportunity_number text,
    agency text,
    title text not null,
    status text not null,
    created_at text not null default current_timestamp,
    updated_at text not null default current_timestamp
);

create table if not exists opportunity_aliases (
    group_id text not null references opportunity_groups(group_id) on delete cascade,
    live_opportunity_id integer not null references live_opportunities(id) on delete cascade,
    source_system text not null,
    source_record_id text not null,
    match_basis text not null check(match_basis in (
        'opportunity_number',
        'source_number',
        'canonical_url',
        'title_close_date'
    )),
    confidence real not null check(confidence >= 0 and confidence <= 1),
    created_at text not null default current_timestamp,
    primary key(group_id, live_opportunity_id),
    unique(source_system, source_record_id)
);

create table if not exists eligibility_rules (
    rule_id text not null,
    rule_version text not null,
    track text not null check(track in ('academic', 'startup')),
    condition text not null,
    outcome text not null,
    severity text not null check(severity in ('caveat', 'block_apply_now', 'hard_block')),
    official_policy_url text not null,
    manual_confirmation_required integer not null check(manual_confirmation_required in (0, 1)),
    primary key(rule_id, rule_version)
);

create table if not exists eligibility_rule_agencies (
    rule_id text not null,
    rule_version text not null,
    agency text not null,
    primary key(rule_id, rule_version, agency),
    foreign key(rule_id, rule_version) references eligibility_rules(rule_id, rule_version) on delete cascade
);

create table if not exists eligibility_rule_mechanisms (
    rule_id text not null,
    rule_version text not null,
    mechanism text not null,
    primary key(rule_id, rule_version, mechanism),
    foreign key(rule_id, rule_version) references eligibility_rules(rule_id, rule_version) on delete cascade
);

create table if not exists match_dossiers (
    id integer primary key autoincrement,
    opportunity_id integer not null references live_opportunities(id) on delete cascade,
    profile_id text not null references research_profiles(profile_id) on delete restrict,
    score_weight_version_id text not null references score_weight_versions(version_id) on delete restrict,
    track text not null,
    bucket text not null,
    total_score real not null,
    scientific_fit_score real not null,
    historical_precedent_score real not null,
    eligibility_mechanism_score real not null,
    strategic_value_score real not null,
    deadline_effort_score real not null,
    risk_penalty real not null,
    confidence_score real not null,
    matched_funding_paths_json text not null,
    matched_deer_sources_json text not null,
    precedent_award_links_json text not null,
    official_opportunity_link text not null,
    raw_payload_link text not null,
    applied_rule_versions_json text not null,
    scoring_engine_version text not null,
    eligibility_caveats_json text not null,
    why_fit_summary text not null,
    why_not_summary text not null,
    recommended_next_action text not null,
    generated_at text not null,
    unique(
        opportunity_id,
        track,
        profile_id,
        score_weight_version_id,
        scoring_engine_version,
        generated_at
    )
);

create table if not exists user_labels (
    id integer primary key autoincrement,
    opportunity_id integer not null references live_opportunities(id) on delete cascade,
    label text not null,
    reason text not null,
    created_at text not null default current_timestamp
);

create table if not exists feed_status (
    source_system text primary key,
    last_successful_fetch_at text,
    last_attempted_fetch_at text,
    status text not null check(status in ('ok', 'stale', 'failed')),
    warning text,
    last_error text
);

create table if not exists user_preferences (
    preference_id text primary key,
    preference_type text not null,
    preference_json text not null,
    created_at text not null default current_timestamp,
    updated_at text not null default current_timestamp
);
