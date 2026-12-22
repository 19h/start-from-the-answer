# References

The literature behind *Start from the answer*. The number after each entry is the section of the article that uses it. The word in `code` is its key in [references.bib](references.bib).

The papers themselves are not copied here, because most of them are not ours to redistribute. Every link goes to the publisher, the authors or a preprint server.

## Devirtualization

- Rolf Rolles, [Unpacking Virtualization Obfuscators](https://www.usenix.org/legacy/event/woot09/tech/full_papers/rolles.pdf), WOOT 2009. Section 2. `rolles2009`
- Monirul Sharif, Andrea Lanzi, Jonathon Giffin, Wenke Lee, [Automatic Reverse Engineering of Malware Emulators](https://doi.org/10.1109/SP.2009.27), IEEE S&P 2009. Section 2. `sharif2009`
- Kevin Coogan, Gen Lu, Saumya Debray, [Deobfuscation of Virtualization-Obfuscated Software: A Semantics-Based Approach](https://doi.org/10.1145/2046707.2046739), CCS 2011. The closest ancestor of this method. Sections 2 and 10. `coogan2011`
- Johannes Kinder, [Towards Static Analysis of Virtualization-Obfuscated Binaries](https://doi.org/10.1109/WCRE.2012.16), WCRE 2012. Section 2. `kinder2012`
- Babak Yadegari, Brian Johannesmeyer, Benjamin Whitely, Saumya Debray, [A Generic Approach to Automatic Deobfuscation of Executable Code](https://doi.org/10.1109/SP.2015.47), IEEE S&P 2015. Section 2. `yadegari2015generic`
- Babak Yadegari, Saumya Debray, [Symbolic Execution of Obfuscated Code](https://doi.org/10.1145/2810103.2813663), CCS 2015. Sections 2, 10 and 14. `yadegari2015symbolic`
- Tim Blazytko, Moritz Contag, Cornelius Aschermann, Thorsten Holz, [Syntia: Synthesizing the Semantics of Obfuscated Code](https://www.usenix.org/conference/usenixsecurity17/technical-sessions/presentation/blazytko), USENIX Security 2017. Sections 2 and 15. `blazytko2017`
- Dongpeng Xu, Jiang Ming, Yu Fu, Dinghao Wu, [VMHunt: A Verifiable Approach to Partially-Virtualized Binary Code Simplification](https://doi.org/10.1145/3243734.3243827), CCS 2018. Section 2. `xu2018`
- Jonathan Salwan, Sébastien Bardin, Marie-Laure Potet, [Symbolic Deobfuscation: From Virtualized Code Back to the Original](https://doi.org/10.1007/978-3-319-93411-2_17), DIMVA 2018. Section 2. `salwan2018`
- Can Bölük, [NoVmp](https://github.com/can1357/NoVmp), 2020. A static devirtualizer for VMProtect x64 3.0 to 3.5. Section 2. `novmp2020`
- NaC-L, [Mergen](https://github.com/NaC-L/Mergen), since 2023. Deobfuscation by lifting to LLVM and optimizing. Section 2. `mergen2023`
- Patrick Kochberger, Sebastian Schrittwieser, Stefan Schweighofer, Peter Kieseberg, Edgar Weippl, [SoK: Automatic Deobfuscation of Virtualization-protected Applications](https://doi.org/10.1145/3465481.3465772), ARES 2021. A survey. `kochberger2021`
- Moritz Schloegel, Tim Blazytko, Moritz Contag, Cornelius Aschermann, Julius Basler, Thorsten Holz, Ali Abbasi, [Loki: Hardening Code Obfuscation Against Automated Attacks](https://www.usenix.org/conference/usenixsecurity22/presentation/schloegel), USENIX Security 2022. The defender's side. There is an [extended version on arXiv](https://arxiv.org/abs/2106.08913). Sections 2, 14 and 15. `schloegel2022`
- Ashwin Sudhir, Zion Leonahenahe Basque, Wil Gibbs, Ati Priya Bajaj, Pulkit Singh Singaria, Mitchell Zakocs, Jie Hu, Moritz Schloegel, Tiffany Bao, Adam Doupé, Yan Shoshitaishvili, Ruoyu Wang, [Pushan: Trace-Free Deobfuscation of Virtualization-Obfuscated Binaries](https://arxiv.org/abs/2603.18355), on arXiv since March 2026, to appear at NDSS 2027. Section 2. `sudhir2026`

About the inside of VMProtect 3:

- fvrmatteo, [Tickling VMProtect with LLVM: Part 1](https://secret.club/2021/09/08/vmprotect-llvm-lifting-1.html), 2021. `fvrmatteo2021`
- Mitch Zakocs, [VMProtect 3: Virtualization-Based Software Obfuscation Pt. 2](https://www.zakocs.com/blog/vmprotect3), 2021. `zakocs2021`
- r0da, [Quick look around VMP 3.x - Part 3: Virtualization](https://whereisr0da.github.io/blog/posts/2021-02-16-vmp-3/), 2021. `r0da2021`

## Slicing, symbols and experiments

- Mark Weiser, [Program Slicing](https://doi.org/10.1109/TSE.1984.5010248), IEEE Transactions on Software Engineering, 1984. The revised version of the paper from ICSE 1981. Section 2. `weiser1984`
- Bogdan Korel, Janusz Laski, [Dynamic Program Slicing](https://doi.org/10.1016/0020-0190%2888%2990054-3), Information Processing Letters, 1988. Section 2. `korel1988`
- Hiralal Agrawal, Joseph R. Horgan, [Dynamic Program Slicing](https://doi.org/10.1145/93542.93576), PLDI 1990. Section 2. `agrawal1990`
- Xiangyu Zhang, Rajiv Gupta, Youtao Zhang, [Precise Dynamic Slicing Algorithms](https://doi.org/10.1109/ICSE.2003.1201211), ICSE 2003. Section 2. `zhang2003`
- Andreas Zeller, [Isolating Cause-Effect Chains from Computer Programs](https://doi.org/10.1145/587051.587053), FSE 2002. Section 2. `zeller2002`
- James C. King, [Symbolic Execution and Program Testing](https://doi.org/10.1145/360248.360252), Communications of the ACM, 1976. Section 2. `king1976`
- Patrice Godefroid, Nils Klarlund, Koushik Sen, [DART: Directed Automated Random Testing](https://doi.org/10.1145/1065010.1065036), PLDI 2005. Sections 2 and 10. `godefroid2005`
- Edward J. Schwartz, Thanassis Avgerinos, David Brumley, [All You Ever Wanted to Know About Dynamic Taint Analysis and Forward Symbolic Execution (but might have been afraid to ask)](https://doi.org/10.1109/SP.2010.26), IEEE S&P 2010. Section 2. `schwartz2010`
- Leonardo de Moura, Nikolaj Bjørner, [Z3: An Efficient SMT Solver](https://doi.org/10.1007/978-3-540-78800-3_24), TACAS 2008. Section 2. `demoura2008`

## Learning, proving and simplifying

- C. Leonard Berman, Louise H. Trevillyan, [Functional comparison of logic designs for VLSI circuits](https://doi.org/10.1109/ICCAD.1989.76990), ICCAD 1989. An early use of cut points. Section 2. `berman1989`
- Andreas Kuehlmann, Viresh Paruthi, Florian Krohm, Malay K. Ganai, [Robust Boolean Reasoning for Equivalence Checking and Functional Property Verification](https://doi.org/10.1109/TCAD.2002.804386), IEEE TCAD, 2002. What the technique had grown into thirteen years later. `kuehlmann2002`
- Dana Angluin, [Learning Regular Sets from Queries and Counterexamples](https://doi.org/10.1016/0890-5401%2887%2990052-6), Information and Computation, 1987. Section 2. `angluin1987`
- Manuel Blum, Michael Luby, Ronitt Rubinfeld, [Self-Testing/Correcting with Applications to Numerical Problems](https://doi.org/10.1016/0022-0000%2893%2990044-W), Journal of Computer and System Sciences, 1993. Section 2. `blum1993`
- H. G. Rice, [Classes of Recursively Enumerable Sets and Their Decision Problems](https://doi.org/10.1090/S0002-9947-1953-0053041-6), Transactions of the AMS, 1953. Section 14. `rice1953`
- Torbjörn Granlund, Peter L. Montgomery, [Division by Invariant Integers using Multiplication](https://doi.org/10.1145/178243.178249), PLDI 1994. Section 9. `granlund1994`
- Michael Beeler, R. William Gosper, Richard Schroeppel, [HAKMEM](https://hdl.handle.net/1721.1/6086), MIT AI Memo 239, 1972. Item 23 is the identity behind the simplest mixed Boolean-arithmetic expression. Section 15. `hakmem1972`
- Yongxin Zhou, Alec Main, Yuan Xiang Gu, Harold Johnson, [Information Hiding in Software with Mixed Boolean-Arithmetic Transforms](https://doi.org/10.1007/978-3-540-77535-5_5), WISA 2007. Section 15. `zhou2007`
- Binbin Liu, Junfu Shen, Jiang Ming, Qilong Zheng, Jing Li, Dongpeng Xu, [MBA-Blast: Unveiling and Simplifying Mixed Boolean-Arithmetic Obfuscation](https://www.usenix.org/conference/usenixsecurity21/presentation/liu-binbin), USENIX Security 2021. Section 15. `liu2021`
- Benjamin Reichenwallner, Peter Meerwald-Stadler, [Efficient Deobfuscation of Linear Mixed Boolean-Arithmetic Expressions](https://doi.org/10.1145/3560831.3564256), Checkmate 2022. Section 15. `reichenwallner2022`
- National Institute of Standards and Technology, [FIPS 180, Secure Hash Standard](https://csrc.nist.gov/pubs/fips/180/final), 1993, and its successor [FIPS 180-1](https://csrc.nist.gov/pubs/fips/180-1/final), 1995. Section 12. `fips180`

## Tools

- [RAX](https://github.com/HexRaysSA/rax), the emulator. The version that was used is in [rax/](rax/). `rax`
- [iced](https://github.com/icedland/iced), the x86 decoder. The scripts use its Python package, iced-x86.
- [Z3](https://github.com/Z3Prover/z3), the solver
- [Unicorn](https://github.com/unicorn-engine/unicorn), for the second opinion in section 4
- Gynvael Coldwind, [BSWAP + 66h prefix](https://gynvael.coldwind.pl/?id=268), 2009, on an instruction that emulators and processors disagree about. Section 4. `coldwind2009`
- Mentioned: [Qiling](https://github.com/qilingframework/qiling), [Triton](https://github.com/JonathanSalwan/Triton), [Miasm](https://github.com/cea-sec/miasm) and [Tenet](https://github.com/gaasedelen/tenet)
