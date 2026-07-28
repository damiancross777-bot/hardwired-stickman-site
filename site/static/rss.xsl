<?xml version="1.0" encoding="UTF-8"?>
<!--
  Browsers do not style RSS. Firefox dropped its built-in feed preview in v64
  and Chrome never had one, so clicking a feed link shows the raw document tree
  and a "This XML file does not appear to have any style information" warning.
  That is expected behaviour rather than a fault in the feed, but it looks
  broken to anyone who clicks it out of curiosity rather than to subscribe.

  This stylesheet is applied by the browser only. Feed readers ignore
  xml-stylesheet entirely and parse the RSS underneath unchanged, so adding it
  cannot affect subscribers.
-->
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
  <xsl:output method="html" version="1.0" encoding="UTF-8" indent="yes"/>
  <xsl:template match="/">
    <html>
      <head>
        <title><xsl:value-of select="rss/channel/title"/> — RSS Feed</title>
        <meta charset="utf-8"/>
        <meta name="viewport" content="width=device-width, initial-scale=1"/>
        <link rel="stylesheet" href="/static/css/styles.css"/>
      </head>
      <body>
        <header class="site-header">
          <a class="brand" href="/">
            <img src="/static/img/logo.svg" alt="" width="48" height="48"/>
            <span>
              <strong><xsl:value-of select="rss/channel/title"/></strong>
              <small>RSS feed</small>
            </span>
          </a>
        </header>

        <main id="main">
          <article class="article narrow">
            <header class="page-header">
              <p class="eyebrow">RSS FEED</p>
              <h1><xsl:value-of select="rss/channel/title"/></h1>
              <p class="lede"><xsl:value-of select="rss/channel/description"/></p>
            </header>

            <div class="prose">
              <section class="copyright-notice">
                <p><strong>This is a feed, not a web page.</strong> Paste this page's address into a feed reader to get new episodes automatically. If you just want to read, head to <a href="/episodes/">all episodes</a> instead.</p>
              </section>

              <h2>Latest episodes in this feed</h2>
              <ol class="findings">
                <xsl:for-each select="rss/channel/item">
                  <li>
                    <span><xsl:value-of select="position()"/></span>
                    <p>
                      <a href="{link}"><strong><xsl:value-of select="title"/></strong></a>
                      <br/>
                      <small><xsl:value-of select="pubDate"/></small>
                      <br/>
                      <xsl:value-of select="description"/>
                    </p>
                  </li>
                </xsl:for-each>
              </ol>
            </div>
          </article>
        </main>

        <footer class="site-footer">
          <div>
            <strong><xsl:value-of select="rss/channel/title"/></strong>
            <p><a href="/">Back to the site</a></p>
          </div>
          <p class="footer-copyright"><xsl:value-of select="rss/channel/copyright"/></p>
        </footer>
      </body>
    </html>
  </xsl:template>
</xsl:stylesheet>
