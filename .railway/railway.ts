import { defineRailway, github, project, service } from 'railway/iac';

export default defineRailway((ctx) => {
  const source = github('Tanishq0211/ubi-practice-desk', { branch: 'main' });
  const build = { builder: 'DOCKERFILE' as const, dockerfilePath: 'Dockerfile' };
  const common = {
    DATABASE_URL: ctx.shared.DATABASE_URL,
    SUPABASE_URL: ctx.shared.SUPABASE_URL,
    SUPABASE_SERVICE_KEY: ctx.shared.SUPABASE_SERVICE_KEY,
    SUPABASE_STORAGE_BUCKET: 'practice-originals',
  };
  const api = service('api', {
    source, build,
    healthcheck: '/healthz', healthcheckTimeout: 120,
    env: { ...common, COOKIE_SECURE: '1', APP_ORIGINS: ctx.shared.APP_ORIGINS },
  });
  const worker = service('worker', {
    source, build, start: 'python -m backend.worker',
    env: common,
  });
  return project('ubi-practice-desk', {
    variables: {
      ignore: ['RAILWAY_*', 'worker/ENABLE_GEMINI_HANDWRITING', 'worker/GEMINI_*', 'api/SIGNUP_ENABLED'],
    },
    resources: [api, worker],
  });
});
