# Backdated AI-written papers

Found 2026-11-13, during the search for a pre-2020 human text that Pangram flags as AI (none found;
about 45 hand tests, all human). This is a side finding from that search.

## Eduzone: "Metaverse Marketing" (labelled 2018, DOI registered 2023)

- **Title:** Metaverse Marketing: Novel Challenges, Opportunities, and Strategic Approaches
- **DOI:** https://doi.org/10.56614/eiprmj.v7i2y18.344
- **Journal:** Eduzone: International Peer Reviewed/Refereed Academic Multidisciplinary Journal (Edu Publications)
- **Article page:** https://www.eduzonejournal.com/index.php/eiprmj/article/view/344
- **In our corpus:** `computer-ethics/library.sqlite3`, paper_id 49614, year 2018

### Why it is probably not from 2018

1. **Crossref:** `issued` is 2018, but the DOI was **created 2023-08-14T10:22:30Z**
   (`https://api.crossref.org/works/10.56614/eiprmj.v7i2y18.344`). The issue label (`v7i2y18`) says 2018.
2. **Topic:** "metaverse marketing" became a buzzword after Facebook renamed itself Meta (October 2021).
   The text also mentions "integrating adaptive AI models", virtual influencers, and blockchain/cryptocurrency commerce.
3. **Style:** the text has these LLM markers:
   - bold "Label: explanation" lists;
   - "Here are some ways in which…";
   - "navigate the Metaverse marketing landscape";
   - "paramount challenges";
   - a conclusion that opens by quoting the paper's own title and says it "has delved into the uncharted territories".
4. **Score:** it has the highest LLM-vocabulary score (below) of any pre-2020 window in the 3,484-window sample: 37.7.
   One known ChatGPT text scores 41.1. The best legitimate pre-2020 texts score:
   - a 2016 university strategic plan: 29;
   - an Ecology & Society paper from 2017: 27;
   - the median academic window: 6.5;
   - the best Hacker News and StackExchange answers: about 11.

Not yet checked:
- whether the PDF's own metadata dates are from 2023;
- whether the article appeared in an archived copy of the journal's site before 2021;
- whether Pangram flags it.

### Follow-up

Check whether the backdating is systematic. Pull every Crossref DOI under prefix `10.56614` with an `issued` year
before 2021, compare it with its `created` date, and see how many back issues were registered in bulk in 2023.
Score their text the same way.

## The vocabulary score (how this was found)

The score measures how dense a text is in words whose use rose sharply after ChatGPT
(Kobak et al. 2024, "Delving into ChatGPT usage in academic writing"; Liang et al. 2024).
It is calculated per 750 words:

`4 × distinct strong-marker stems + distinct medium markers + 2 × phrase hits`

Topical uses are excluded: "navigation", "empowerment" and "realm" are not counted as stems.

- **Strong markers:**
  - delve, tapestry, testament, underscore, showcase, intricate, pivotal, realm, meticulous
  - commendable, multifaceted, nuanced, embark, unwavering, seamless, holistic, paramount
  - invaluable, resonate, foster, navigate, vibrant, bustling, nestled, captivating
  - harness, elevate, empower, transformative, boast, ever-evolving, noteworthy, insightful
  - leverage, streamline, bolster, intricacies, profound, garner, unravel, enduring
- **Medium markers:**
  - crucial, comprehensive, notably, additionally, furthermore, moreover
  - enhance, insight(s), landscape, robust, valuable, dynamic, align, ensure
  - journey, essential, vital, diverse, innovative, significant
  - potential, overall, ultimately, strategy, key, effectively
- **Phrases:**
  - "it's/it is important to", "in conclusion", "in summary"
  - "plays a crucial/key/vital/pivotal role", "here are some/a few", "whether you're"
  - "remember, / remember that", "by doing so / by following these", "not only … but also"
  - "a wide/broad/diverse range/array/variety of", "can/may help (you)"
  - "when it comes to", "at the end of the day", "keep in mind"

It is crude, with only one AI control text. Even the most marker-dense human text (strategic plans) is
classed as 100% human by Pangram, so a high score is a lead to check, not a verdict. Its use here is to
find text whose stated date is impossible. Running it over every pre-2020 paper in the full libraries
would show whether everything scoring above about 35 turns out to be backdated.

## The excerpt (755 words, as extracted)

Jurisdictional Complications: The Metaverse is a global space, making jurisdiction and regulatory compliance a complex task. Companies need to be mindful that their activities comply with international rules and laws, particularly around data protection and consumer rights. They may need to adjust their approach based on different territories' regulations.

Content Management: The participatory nature of the Metaverse can make content management tricky due to usergenerated content. Managing brand reputation in such an environment will require vigilant monitoring and reaction to inappropriate content or misuse of the brand's virtual space [46].

Technical Challenges: Building and maintaining a Metaverse presence will require significant technical resources. Many businesses will have to invest in new infrastructure and hire or train staff to ensure their Metaverse initiatives are successful. Offsetting these challenges might involve creating strategic partnerships with tech firms and hiring the right talent.

Understanding and Engaging the Audience: The Metaverse opens access to a broad range of diverse audiences. It can be challenging to understand the demographics and psychographics of the audience in this newfound territory. Developing audience personas that reflect the users of the Metaverse and integrating adaptive AI models can help tackle this issue.

Despite these challenges, the Metaverse's potential benefits for engagement, innovation, and reach are significant. Foresighted strategies, investing and adapting to new technology, and maintaining the agility and flexibility to evolve within this space, will be essential in overcoming these obstacles. Marketers will require creativity, adaptability, and a keen understanding of their users and technology to successfully navigate the Metaverse marketing landscape [47-51]].

FUTURE OF METAVERSE The future of the Metaverse is highly anticipated to revolutionize the digital world, with numerous implications for marketing strategies. By creating an immersive, interactive, and virtually physical online world, it will likely represent the next significant step in digital interaction and evolve how businesses engage with consumers [52]. Here are some ways in which the Metaverse may impact marketing strategies and ways businesses can prepare.

Enhanced Customer Experience: The Metaverse will allow the creation of incredibly immersive brand experiences. Marketers can leverage this to engage with consumers in a whole new way, by offering experiences that transcend physical boundaries. For example, potential customers could virtually 'try on' clothes or 'test drive' cars.

To prepare, businesses should start thinking about how to create immersive experiences that align with their brand values, customer needs, and product offerings. R&D and marketing teams need to start working together to explore how their products or services can be virtually represented.

To adapt to this, businesses need to innovate their ideas about advertising contextually, adding value to the consumers' experiences rather than intruding upon them. They also need to develop a deep understanding of privacy and data ethics in this new space [53].

Influencer Marketing and Brands Ambassadors: The Metaverse will also change how influencer marketing and brand ambassadorships work. Existing human influencers may be replaced or joined by virtual influencers, offering creative new opportunities.

Brands should stay informed about this budding type of marketing and be prepared to partner with both human and non-human entities to champion their goods or services [54].

Ecommerce and Transactions: The Metaverse will fuse entertainment and commerce in such a seamless way that shopping will become a part of the entertainment process. Transaction methods will likely also evolve, with blockchain and cryptocurrency becoming increasingly commonplace [55].Businesses need to become familiar with these technologies now, so they're ready when the time comes. They should also conceptualize unique ways to integrate shopping experiences within the entertainment aspects of the Metaverse.

To utilize this, businesses need to invest in advanced analytics and AI to process this data and gain insights efficiently and ethically. Building this data-oriented culture early will pay dividends when the Metaverse matures [55,56].

CONCLUSION "Metaverse Marketing: Novel Challenges, Opportunities, and Strategic Approaches" has delved into the uncharted territories of the evolving digital world, presenting both unprecedented challenges and significant opportunities. The potent combination of immersive interaction, personalization, and technological advancement embodies the future of the Metaverse.

The opportunities highlighted within the Metaverse include creating enhanced customer experiences, opening new advertising avenues, innovating influencer marketing and brand ambassadorships, integrating e-commerce into the entertainment fabric, and utilizing advanced data collection practices. These present unique possibilities to redefine the interaction between businesses and their customers, suggesting a marketing paradigm shift.However, these opportunities come paired with paramount challenges. The Metaverse adds complexity to privacy and data ethical issues, strains on technological adaptations, and the necessity to swiftly redesign marketing strategies. Moreover, face the inherent unpredictability of this evolving, immersive digital space.
