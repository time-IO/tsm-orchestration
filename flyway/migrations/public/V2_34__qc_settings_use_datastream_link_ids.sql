-- STA datastream ids change from SMS device property ids to SMS datastream link ids.
-- This migration moves the datastreams referenced in saved QC settings to the new ids.
DO
$$
    DECLARE
        rec        record;
        expression text;
        marker     text;
    BEGIN
        PERFORM set_config('client_min_messages', 'notice', true);

        -- Check whether DSM tables already exist.
        IF to_regclass('dsm_db.quality_control_function_argument') IS NULL THEN
            RAISE NOTICE 'No QC settings found, skipping datastream id migration';
            RETURN;
        END IF;

        -- Map each selected datastream to its new id. new_id stays NULL if the thing of the
        -- datastream has no link or several links (split datastream) for its device property.
        CREATE TEMP TABLE qc_datastream_migration ON COMMIT DROP AS
        SELECT s.id                                 AS setting_id,
               s.name                               AS setting_name,
               f.id                                 AS function_id,
               a.id                                 AS argument_id,
               e.ord,
               e.element,
               e.element ->> '@iot.id'              AS old_id,
               e.element #>> '{Thing,@iot.id}'      AS thing_id,
               e.element ->> 'alias'                AS old_alias,
               links.ids                            AS link_ids,
               CASE WHEN cardinality(links.ids) = 1 THEN links.ids[1] END AS new_id,
               NULL::text                           AS new_alias
        FROM dsm_db.quality_control_function_argument a
        JOIN dsm_db.quality_control_function f ON f.id = a.quality_control_function_id
        JOIN dsm_db.quality_control_setting s ON s.id = f.quality_control_setting_id
        LEFT JOIN dsm_db.database d ON d.permission_group_id = s.permission_group_id
        CROSS JOIN LATERAL jsonb_array_elements(
            CASE
                WHEN jsonb_typeof(a.input::jsonb -> 'value') = 'array'
                    THEN a.input::jsonb -> 'value'
                ELSE '[]'::jsonb
            END
        ) WITH ORDINALITY AS e(element, ord)
        LEFT JOIN LATERAL (
            SELECT array_agg(l.id ORDER BY l.id) AS ids
            FROM public.sms_datastream_link l
            JOIN public.sms_device_mount_action m ON m.id = l.device_mount_action_id
            WHERE l.device_property_id::text = e.element ->> '@iot.id'
              AND m.configuration_id::text = e.element #>> '{Thing,@iot.id}'
              AND lower(l.datasource_id) = lower(d.username)
        ) links ON true
        WHERE a.type = 'datastream'
          AND e.element ->> '@iot.id' IS NOT NULL;

        -- Without any SMS links nothing could be mapped, so abort instead of skipping everything.
        IF EXISTS (SELECT 1 FROM qc_datastream_migration)
            AND NOT EXISTS (SELECT 1 FROM public.sms_datastream_link) THEN
            RAISE EXCEPTION 'QC settings reference STA datastreams, but public.sms_datastream_link is empty'
                USING HINT = 'Synchronize the SMS data and run the migration again.';
        END IF;

        -- Derive the new aliases. Only generated aliases change, custom ones are kept.
        UPDATE qc_datastream_migration
        SET new_alias = CASE old_alias
                            WHEN format('T%sS%s', thing_id, old_id) THEN format('T%sS%s', thing_id, new_id)
                            ELSE old_alias
                        END
        WHERE new_id IS NOT NULL;

        CREATE TEMP TABLE qc_alias_collision ON COMMIT DROP AS
        SELECT DISTINCT m.function_id, m.setting_id, m.setting_name, m.new_alias AS alias
        FROM qc_datastream_migration m
        JOIN qc_datastream_migration u ON u.function_id = m.function_id
        WHERE m.new_id IS NOT NULL
          AND m.new_alias <> m.old_alias
          AND u.new_id IS NULL
          AND u.old_alias = m.new_alias;

        UPDATE qc_datastream_migration
        SET new_alias = old_alias
        WHERE function_id IN (SELECT function_id FROM qc_alias_collision);

        -- Replace id, alias and STA links of the migrated datastreams within the arguments.
        -- Datastreams without a new id and all other fields are kept.
        UPDATE dsm_db.quality_control_function_argument a
        SET input = jsonb_set(
            a.input::jsonb,
            '{value}',
            (
                SELECT jsonb_agg(
                    CASE
                        WHEN m.new_id IS NULL THEN e.element
                        ELSE (
                            SELECT jsonb_object_agg(
                                kv.key,
                                CASE
                                    WHEN kv.key = '@iot.id' THEN to_jsonb(m.new_id)
                                    WHEN kv.key = 'alias' THEN coalesce(to_jsonb(m.new_alias), kv.value)
                                    WHEN kv.key ~ '@iot\.(self|navigation)Link$' AND jsonb_typeof(kv.value) = 'string'
                                        THEN to_jsonb(replace(
                                            kv.value #>> '{}',
                                            format('Datastreams(%s)', m.old_id),
                                            format('Datastreams(%s)', m.new_id)
                                        ))
                                    ELSE kv.value
                                END
                            )
                            FROM jsonb_each(e.element) kv
                        )
                    END
                    ORDER BY e.ord
                )
                FROM jsonb_array_elements(a.input::jsonb -> 'value') WITH ORDINALITY AS e(element, ord)
                LEFT JOIN qc_datastream_migration m ON m.argument_id = a.id AND m.ord = e.ord
            )
        )::json
        WHERE a.id IN (SELECT argument_id FROM qc_datastream_migration WHERE new_id IS NOT NULL);

        -- Replace the renamed aliases in function expressions.
        FOR rec IN
            SELECT a.id,
                   a.input::jsonb ->> 'value' AS expression,
                   r.old_aliases,
                   r.new_aliases
            FROM dsm_db.quality_control_function_argument a
            JOIN (
                SELECT function_id,
                       array_agg(old_alias) AS old_aliases,
                       array_agg(new_alias) AS new_aliases
                FROM (
                    SELECT DISTINCT function_id, old_alias, new_alias
                    FROM qc_datastream_migration
                    WHERE old_alias <> new_alias
                ) renamed
                GROUP BY function_id
            ) r ON r.function_id = a.quality_control_function_id
            WHERE a.type = 'function'
              AND jsonb_typeof(a.input::jsonb -> 'value') = 'string'
            LOOP
                expression := rec.expression;
                -- Replace via placeholders, as a new alias may equal the old alias of another
                -- datastream and would otherwise be replaced twice.
                FOR i IN 1..cardinality(rec.old_aliases)
                    LOOP
                        marker := chr(1) || i || chr(1);
                        expression := regexp_replace(
                            expression, '\m' || rec.old_aliases[i] || '\M', marker, 'g'
                        );
                    END LOOP;
                FOR i IN 1..cardinality(rec.new_aliases)
                    LOOP
                        marker := chr(1) || i || chr(1);
                        expression := replace(expression, marker, rec.new_aliases[i]);
                    END LOOP;
                UPDATE dsm_db.quality_control_function_argument
                SET input = jsonb_set(input::jsonb, '{value}', to_jsonb(expression))::json
                WHERE id = rec.id;
            END LOOP;

        -- Report the datastreams that were not migrated and have to be selected again.
        FOR rec IN
            SELECT * FROM qc_datastream_migration WHERE new_id IS NULL ORDER BY setting_id, argument_id, ord
            LOOP
                RAISE WARNING 'QC setting % (%), function %, argument %: datastream % on thing % not migrated, %',
                    rec.setting_id, rec.setting_name, rec.function_id, rec.argument_id, rec.old_id, rec.thing_id,
                    CASE
                        WHEN cardinality(rec.link_ids) > 1
                            THEN 'split into datastream links ' || array_to_string(rec.link_ids, ', ')
                        ELSE 'no matching datastream link'
                    END;
            END LOOP;

        FOR rec IN
            SELECT function_id, setting_id, setting_name, string_agg(alias, ', ' ORDER BY alias) AS aliases
            FROM qc_alias_collision
            GROUP BY function_id, setting_id, setting_name
            ORDER BY setting_id, function_id
            LOOP
                RAISE WARNING 'QC setting % (%), function %: aliases kept, new alias % already used by a datastream that was not migrated',
                    rec.setting_id, rec.setting_name, rec.function_id, rec.aliases;
            END LOOP;
    END
$$;
