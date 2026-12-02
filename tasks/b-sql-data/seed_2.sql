insert into startups (id, name, industry) values
(5, 'Ghostline', 'fintech'),     -- no applications at all, but has sessions
(6, 'Rebound', 'edtech'),        -- rejected once, then completed
(7, 'Stallpoint', 'agritech'),   -- only in_review + rejected, has a session
(8, 'Nordlys', 'retail');        -- same name as startup 2, different company

insert into applications (startup_id, cohort, status) values
(6, 'spring-2026', 'rejected'),
(6, 'fall-2026', 'completed'),
(7, 'spring-2026', 'rejected'),
(7, 'fall-2026', 'in_review'),
(8, 'fall-2026', 'completed');

insert into mentor_sessions (startup_id, mentor_id, session_date) values
(5, 1, '2026-09-12'),
(6, 1, '2026-10-15'),
(6, 2, '2026-10-15'),   -- two sessions on the same day
(7, 2, '2026-09-30'),
(8, 1, '2026-11-03');