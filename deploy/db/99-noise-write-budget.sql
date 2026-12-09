-- A05/Huzhou cloud demo: preserve every noise scalar sample, but persist a full
-- 4 KB waveform only for samples collected during seconds 00-04 of each minute.
-- Existing rows are untouched. The AI acoustic correlation uses the simulator's
-- separate local-runtime frame stream and is not affected by this trigger.
BEGIN;
CREATE OR REPLACE FUNCTION public.keep_sparse_noise_waveforms()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.raw_binary IS NOT NULL
     AND (floor(extract(epoch FROM NEW.collect_time))::bigint % 60) >= 5 THEN
    NEW.raw_binary := NULL;
  END IF;
  RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS trg_noise_raw_one_per_minute ON public.device_noise_data;
CREATE TRIGGER trg_noise_raw_one_per_minute
BEFORE INSERT ON public.device_noise_data
FOR EACH ROW EXECUTE FUNCTION public.keep_sparse_noise_waveforms();
COMMIT;
