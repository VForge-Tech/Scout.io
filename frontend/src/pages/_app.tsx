import type { AppProps } from 'next/app';
import Head from 'next/head';
import { useRouter } from 'next/router';
import { useEffect } from 'react';
import { Toasts } from '../components/Toasts';
import '../styles/globals.css';

export default function App({ Component, pageProps }: AppProps) {
  const router = useRouter();

  useEffect(() => {
    // GitHub Pages answers an address it has no file for with 404.html, which sends
    // the browser here with the address in the query.
    const params = new URLSearchParams(window.location.search);
    const route = params.get('route') || params.get('path');
    // Only addresses on this site: "//host" would leave it.
    if (route && /^\/(?!\/)/.test(decodeURIComponent(route))) {
      window.history.replaceState({}, '', window.location.pathname + window.location.hash);
      router.replace(decodeURIComponent(route) + window.location.hash, undefined, { shallow: true });
    }
  }, [router]);

  return (
    <Toasts>
      <Head>
        <meta name="viewport" content="width=device-width, initial-scale=1" />
        <title>Scout.io</title>
      </Head>
      <Component {...pageProps} />
    </Toasts>
  );
}
