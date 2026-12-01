import pytest

from web_openness.probes.page_signals import PageSignalsHTMLParser


@pytest.mark.parametrize(
    "html",
    [
        "<p>This is a real paywalled article. It costs just <strong>$0.01</strong> to read.</p>",
        "<article><button>Unlock · 1¢</button></article>",
        "<a>Purchase this article for $31.50 USD</a>",
        "<p>Pay £2 to continue reading.</p>",
    ],
)
def test_one_time_price(html: str) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed(html)
    assert parser.purchase_notice.found
    assert not parser.paid_notice  # A one-time price is not subscription evidence.


@pytest.mark.parametrize(
    "html",
    [
        "<p>This article costs $0.00 to read.</p>",
        "<button>Unlock for $5/month</button>",
        "<p>It costs $1 to read.</p>",  # What costs $1?
        "<a href='/other-work'>Buy this article for $1</a>",
        "<article><button>Unlock for 1¢</button></article><article>Other item</article>",
        "<button>Unlock for $1</button>",  # A payment control for what?
        "<p>Read the rest for $1, or read it free here.</p>",
        "<blockquote><p>Read the rest for $1.</p></blockquote>",
        "<nav><a>Buy this article for $1</a></nav>",
        "<pre><button>Unlock · 1¢</button></pre>",
        '<aside aria-hidden="true"><p>Continue reading for €2</p></aside>',
        "<div hidden><div>Example</div><button>Unlock for $2</button></div>",
        "<article><div inert><button>Unlock for 1¢</button></div></article>",
        "<p>Continue reading for</p><p>$1</p>",
        "<p>Pay $5 to support the author.</p>",
        "<p>Buy this article for $1" + " " * 512 + " per month</p>",
    ],
)
def test_price_not_a_gate(html: str) -> None:
    parser = PageSignalsHTMLParser()
    parser.feed(html)
    assert not parser.purchase_notice.found
