// Run ./scripts/orval.sh or manually with `bun run orval`
// https://orval.dev/docs/guides/react-query
import { camel } from '@orval/core';
import { defineConfig } from 'orval';

export default defineConfig({
  quickticket: {
    input: {
      target: [
        'http://localhost:8000/api/openapi.json', // `uv run quickticket dev`
        './quickticket.json',
      ],
    },
    output: {
      target: 'src/api/quickticket.ts',
      client: 'react-query',
      schemas: 'src/api/model',
      mode: 'tags-split',
      // Since we have a custom axios client, we don't need base URL here
      // baseUrl: {
      //   runtime: 'import.meta.env.PUBLIC_API_URL',
      // },
      // https://orval.dev/docs/reference/configuration/output#mock
      // mock: true,
      tagsSplitDeduplication: true,
      clean: true,
      formatter: 'biome',
      // https://orval.dev/docs/guides/custom-axios/
      httpClient: 'axios',
      override: {
        mutator: {
          path: 'src/lib/api.ts',
          name: 'specApi',
        },
        // Infinite variants (useGetEventsInfinite & co.) for keyset-paginated
        // lists — only endpoints with a `next` param get one.
        // https://orval.dev/docs/guides/react-query#infinite-queries
        query: {
          useInfinite: true,
          useInfiniteQueryParam: 'next',
        },
        operationName: (operation) => {
          // FastAPI auto ids are "{handler}_{path}_{method}":
          // get_event_api_events__event_id__get -> "get_event"
          // orval uses the return verbatim for the function name and
          // pascal-cases it for types/hooks, so camel-case it here.
          return camel(operation.operationId?.split('_api_')[0] ?? '');
        },
        // https://orval.dev/docs/reference/configuration/output#type-generation-options
        useDates: false, // real Date objects need a response converter; keep strings
        useBigInt: true,
        useBrandedTypes: true, // NewType
        useNamedParameters: true,
        useDeprecatedOperations: false,
      },
    },
  },
});
