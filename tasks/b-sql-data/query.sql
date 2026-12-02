SELECT s.name,
       COUNT(ms.id)        AS session_count,
       MAX(ms.session_date) AS last_session_date
FROM startups s
         LEFT JOIN mentor_sessions ms ON ms.startup_id = s.id
where EXISTS(
    SELECT 1
    FROM applications a
    WHERE a.startup_id = s.id
        AND a.status = 'completed'
)
GROUP BY s.id
ORDER BY s.name;