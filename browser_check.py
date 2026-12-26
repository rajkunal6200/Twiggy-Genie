import sys, os
from playwright.sync_api import sync_playwright

with sync_playwright() as a:
    b = a.chromium.launch(executable_path=os.getenv("CHROME"))
    for w, h in [(1340, 850), (390, 844)]:
        p = b.new_page(viewport=dict(width=w, height=h))
        p.set_default_timeout(5000)
        p.on("pageerror", lambda e: print("Error", e))
        p.goto(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
        p.wait_for_selector(".pick", state="attached")
        assert p.evaluate("document.body.scrollWidth<=innerWidth")
        p.click("#compareBar button")
        p.wait_for_selector(".chooseMeal")
        assert p.locator(".chooseMeal").count() == 3
        assert p.evaluate("document.body.scrollWidth<=innerWidth")
        p.locator(".chooseMeal").first.click()
        p.wait_for_selector("text=Yes, place order")
        p.reload()
        p.wait_for_selector(".pick", state="attached")
        p.once("dialog", lambda d: d.accept())
        p.evaluate("clearCart()")
        p.wait_for_function("document.querySelector('#count').textContent==='0 items'")
        p.click("text=Spicy under")
        p.wait_for_selector("text=Yes, place order")
        p.fill("#text", "make it two")
        p.press("#text", "Enter")
        p.wait_for_selector("text=2 ×")
        p.locator("text=Yes, place order").last.click()
        p.wait_for_selector("text=Order placed!")
        p.click("#menuTab")
        p.wait_for_selector("text=Full menu")
        p.locator("#results button.accent").first.click()
        p.wait_for_function("document.querySelector('#count').textContent==='1 item'")
        print("Passed", w)
    host = b.new_page(viewport=dict(width=1300, height=900))
    host.goto(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000")
    host.click("text=Invite friends")
    url = host.get_by_label("Invite link").input_value()
    friend = b.new_page(viewport=dict(width=390, height=844))
    friend.goto(url)
    friend.fill("#groupSearch", "dosa")
    friend.click("#groupForm button")
    friend.wait_for_selector('#groupChoices :text("Dosa")')
    friend.locator("#groupChoices button").first.click()
    friend.wait_for_function(
        "document.querySelector('#groupStatus').textContent.includes('added')"
    )
    host.wait_for_function("document.querySelector('#count').textContent==='1 item'")
    host.click("text=Close link")
    host.click("text=Weather picks & voice")
    host.select_option("#conditions", "Rainy")
    host.click("text=Find a weather pick")
    host.wait_for_selector('#log :text("Rainy")')
    print("Group and weather passed")

    for width in (360, 768, 1440):
        page = b.new_page(viewport={"width": width, "height": 880})
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(host.url)
        page.click("#menuTab")
        page.wait_for_selector("#results .dishName")
        page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = async (...args) => {
              const res = await original(...args);
              if (args[0].endsWith('search_restaurants') &&
                  JSON.parse(args[1].body).query === 'Paneer')
                await new Promise(resolve => setTimeout(resolve, 650));
              return res;
            };
        }""")
        page.click('#quickFilters button:text-is("Paneer")')
        page.click('#quickFilters button:text-is("Dosa")')
        page.wait_for_selector('#results .dishName:text("Dosa")')
        page.wait_for_timeout(800)
        assert all("dosa" in n.lower() for n in page.locator(".dishName").all_text_contents())
        page.select_option("#sort", "speed")
        page.wait_for_selector('#results:not([aria-busy]) .dishName')
        times = page.locator("#results .dishCopy small").evaluate_all(
            r"els => els.map(e => Number(e.textContent.match(/(\d+) min/)[1]))"
        )
        assert times == sorted(times)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.locator("#results .dishName").first.click()
        page.click('#dishView button:text("Close")')
        page.locator("#results button.outline").first.click()
        page.wait_for_selector(".menuTitle")
        page.click("#summary button")
        page.locator("#results .accent").first.click()
        page.wait_for_function("document.querySelector('#count').textContent==='1 item'")
        page.evaluate("""() => {
            const plus = document.querySelector('#lines .qty button:last-child');
            plus.click(); plus.click(); plus.click();
        }""")
        page.wait_for_function("document.querySelector('#count').textContent==='4 items'")
        page.reload()
        page.wait_for_function("document.querySelector('#count').textContent==='4 items'")
        assert not errors, errors
        print("Search race, sorting, details and fast cart edits passed", width)

    page = b.new_page(viewport=dict(width=390,height=844))
    page.set_default_timeout(6000)
    page.add_init_script("""(() => {
        window.spoken = [];
        const voices = ['A','B'].map(name => ({name,voiceURI:name,lang:'en-IN'}));
        Object.defineProperty(window,'speechSynthesis',{value:{
          getVoices:()=>voices,addEventListener(){},cancel(){},
          speak(u){window.spoken.push([u.text,u.voice?.name,u.rate])}
        }});
        window.SpeechSynthesisUtterance = class {constructor(text){this.text=text}};
        window.SpeechRecognition = class {
          start(){this.onresult({results:[[{transcript:'compare options'}]]});this.onend()}
        };
    })()""")
    page.goto(host.url)
    page.wait_for_selector(".pick",state="attached")
    page.keyboard.press("Alt+v")
    page.select_option("#speaker","B")
    page.select_option("#pace","0.8")
    page.check("#readAll")
    page.check("#contrast")
    page.click("#guide")
    assert page.evaluate("spoken.at(-1).slice(1)") == ["B",0.8]
    page.click("#listen")
    page.wait_for_selector(".chooseMeal")
    assert page.evaluate("spoken.at(-1)[0].includes('Option 1')")
    page.fill("#text","pick the fastest")
    page.press("#text","Enter")
    page.wait_for_selector("text=Yes, place order")
    page.keyboard.press("Alt+b")
    assert page.evaluate("spoken.at(-1)[0].includes('Total')")
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.reload()
    page.wait_for_selector(".pick",state="attached")
    assert page.is_checked("#contrast")
    page.locator("#moods button").first.click()
    page.wait_for_selector('text=Add & review')
    print("Mocked voice selection, shortcuts, accessible preview and mood passed")

    for width in (390, 1280):
        page = b.new_page(viewport={"width":width,"height":844})
        page.set_default_timeout(7000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(host.url)
        page.wait_for_selector(".pick")
        card = page.locator(".pick").first
        dish = card.locator(".stepper").get_attribute("data-dish")
        assert card.locator(".kScore").inner_text().startswith("★")
        assert "Dish" in card.locator(".dScore").inner_text()
        page.evaluate("""() => {
          const original = window.fetch;
          window.fetch = async (...args) => {
            const response = await original(...args);
            if (args[0].endsWith("add_to_cart"))
              await new Promise(resolve => setTimeout(resolve, 350));
            return response;
          };
        }""")
        card.locator(".add").click()
        page.wait_for_timeout(130)
        card.evaluate("""c=>{
          for (let cls of ['up','up','down','up','down'])
            c.querySelector('.'+cls).click()
        }""")
        page.wait_for_function("!pending && basket.items[0]?.quantity === 2")
        card.locator(".down").click()
        page.wait_for_function("!pending && basket.items[0]?.quantity === 1")
        card.locator("h3").click()
        page.click("#dishView .down")
        page.wait_for_function("!pending && basket.items.length === 0")
        assert page.is_disabled("#reviewDish")
        page.click('#dishView button:text("Close")')
        assert card.locator(".add").is_visible()
        card.locator(".kitchenLink").click()
        control = page.locator(f'#results [data-dish="{dish}"]')
        control.locator(".accent").click()
        page.wait_for_function("!pending && basket.items.length === 1")
        control.locator(".down").click()
        page.wait_for_function("!pending && basket.items.length === 0")
        control.locator(".accent").click()
        page.wait_for_function("!pending && basket.items.length === 1")
        if width == 390:
            page.click("#cartDock")
        page.click("#lines .down")
        page.wait_for_function("!pending && basket.items.length === 0")
        page.reload()
        page.wait_for_selector(".pick")
        assert page.locator("#count").text_content()=="0 items"
        assert not errors, errors
        print("Delayed taps, restaurant menu, dialog and remove-to-zero passed",width)
    for width in (360, 1024):
        p = b.new_page(viewport=dict(width=width,height=800))
        p.set_default_timeout(6000)
        p.goto(sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:8000")
        p.click("#shortcuts button:has-text('How to order')")
        assert p.locator("#infoPanel .guideLine").count()==6
        p.click("#infoPanel .guideLine:nth-of-type(4)")
        assert p.locator(".voucher").count()==2
        p.keyboard.press("Escape")
        p.click("#shortcuts button:has-text('Nearby')")
        p.locator("#infoPanel .guideLine").first.click()
        assert "google.com/maps/search/" in p.locator("#infoPanel .mapLink").get_attribute("href")
        assert p.evaluate("document.getElementById('infoPanel').scrollWidth<=document.getElementById('infoPanel').clientWidth")
        p.click("#infoPanel .primary")
        p.wait_for_selector("#results .placeCard")
        p.evaluate("async()=>{await tool('add_to_cart',{dish_id:'D0001'});await refresh()}")
        if width<960:
            p.click("#cartDock")
        p.click("#totals .promo")
        p.wait_for_function("basket.discount===20 && basket.total===323")
        p.click("#totals .primary")
        p.wait_for_selector("text=Yes, place order")
        assert p.evaluate("ticket != null")
        print("Guide, kitchen, map link and savings passed",width)

    context = b.new_context()
    first = context.new_page()
    url = sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:8000"
    requests = []
    first.on("request", lambda r: requests.append(r.url.split("/api/")[1]) if "/api/" in r.url else None)
    first.goto(url)
    first.wait_for_selector(".pick")
    assert requests == ["start"], requests
    first.reload()
    first.wait_for_selector(".pick")
    assert requests == ["start","home"], requests
    second = context.new_page()
    second.goto(url)
    second.wait_for_selector(".pick")
    first.locator(".pick .add").first.click()
    second.wait_for_function("basket.items.length===1",timeout=6000)
    second.locator(".pick .down:visible").first.click()
    first.wait_for_function("basket.items.length===0",timeout=6000)
    print("Single-request boot and two-tab cart sync passed")
