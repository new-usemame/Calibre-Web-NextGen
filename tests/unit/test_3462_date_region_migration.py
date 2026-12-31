"""#3462: an existing app.db gains user.date_region, and its users stay on Automatic."""
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from cps import ub


@pytest.mark.unit
def test_upgrade_adds_date_region_as_automatic(tmp_path):
    engine = create_engine("sqlite:///%s" % (tmp_path / "app.db"))
    ub.Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(ub.User(name="alice", email="a@example.com"))
    session.commit()
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE user DROP COLUMN date_region"))

    ub.migrate_user_table(engine, session)
    ub.migrate_user_table(engine, session)  # a second start-up changes nothing

    with engine.connect() as conn:
        assert conn.execute(text("SELECT date_region FROM user")).fetchall() == [("",)]
